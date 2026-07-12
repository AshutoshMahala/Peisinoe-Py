"""Units and assemblies — the composable templates.

A :class:`Unit` is a named, ordered list of sections with declared params
— a complete, usable prompt on its own. An :class:`Assembly` arranges
units into role-tagged messages (roles live *only* here). Both validate at
construction and expose ``.sha`` / ``full_version()``.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING

from .content import Input, InputValue, Value, normalize_value
from .errors import (
    BuildValidationError,
    DuplicateParam,
    DuplicateSection,
    InvalidMarker,
    PeisinoeError,
    UndeclaredPlaceholder,
    name_hint,
)
from .hashing import hash_value
from .observe import Observer
from .redaction import Sensitive
from .sections import (
    Arrange,
    Child,
    Param,
    Section,
    Select,
    Static,
    _bind_canonical,
    _default_canonical,
    validate_bind_coverage,
)
from .templating import extract_placeholders, whole_placeholder

if TYPE_CHECKING:
    from .resolve import ResolvedPrompt

#: A message's role/label. ``system``/``user``/``assistant`` are chat conventions,
#: but any free string is allowed and ``None`` is a role-less message (§4.4). The
#: role is opaque to the core (never interpreted) but *is* hashed.
Role = str | None

#: Marker values — opaque key→scalar metadata (an escape hatch, like richer tags).
#: NEVER hashed, never interpreted by the core; carried through so consumers
#: (adapters, tooling) can read them. Peisinoe defines no marker vocabulary.
MarkerValue = str | int | bool
Markers = Mapping[str, MarkerValue]


def _freeze_markers(markers: Markers | None, who: str) -> Markers:
    # Twin of peisinoe_tools.storage.coerce.build_markers (the loader pre-validates
    # for friendlier errors; this is the core's own invariant) — change both together.
    out: dict[str, MarkerValue] = {}
    for key, value in dict(markers or {}).items():
        if not isinstance(key, str) or not isinstance(value, str | int | bool):
            raise InvalidMarker(f"{who}: markers must map str -> str|int|bool")
        out[key] = value
    return MappingProxyType(out)


def _undeclared(
    name: str, params: frozenset[str], message: str, path: str
) -> UndeclaredPlaceholder:
    suffix, fields = name_hint(name, params)
    return UndeclaredPlaceholder(f"{message}{suffix}", section_path=path, fields=fields)


def _collect_scope_problems(
    section: Section, params: frozenset[str], path: str
) -> list[PeisinoeError]:
    """Every Input / Select-`on` / bind reference must name a declared param.

    Text ``{{placeholders}}`` are deliberately **not** validated: the declared
    signature *scopes* substitution — a token whose name is declared is a hole;
    any other ``{{…}}`` token is literal content (see resolve). Explicit
    structural references (Input, ``on``, binds) stay strict. Collects *all*
    offenders (across nested cases / items) so a malformed template surfaces
    every problem at once.
    """
    out: list[PeisinoeError] = []
    if isinstance(section, Static):
        for part in section.parts:
            if isinstance(part, Input) and part.param not in params:
                msg = f"Input references undeclared param {part.param!r}"
                out.append(_undeclared(part.param, params, msg, path))
    elif isinstance(section, Select):
        if section.on not in params:
            out.append(
                _undeclared(
                    section.on, params, f"Select selects on undeclared param {section.on!r}", path
                )
            )
        for key, case in section.cases.items():
            out += _collect_scope_problems(case, params, f"{path} > {key}")
    elif isinstance(section, Arrange):
        if section.on not in params:
            out.append(
                _undeclared(
                    section.on, params, f"Arrange selects on undeclared param {section.on!r}", path
                )
            )
        for key, item in section.items.items():
            out += _collect_scope_problems(item, params, f"{path} > {key}")
    elif isinstance(section, Child):
        for value in section.bind.values():
            if isinstance(value, str):
                out += [
                    _undeclared(n, params, f"bind value references undeclared param {n!r}", path)
                    for n in extract_placeholders(value)
                    if n not in params
                ]
    return out


class Unit:
    """A named, ordered composition of sections with declared params."""

    def __init__(
        self,
        name: str,
        params: Sequence[Param | str] = (),
        sections: Sequence[Section] = (),
        joiner: str = "\n\n",
        markers: Markers | None = None,
    ) -> None:
        if not name:
            raise ValueError("Unit name must be non-empty")
        norm: list[Param] = [Param(p) if isinstance(p, str) else p for p in params]
        seen_params: set[str] = set()
        for p in norm:
            if p.name in seen_params:
                raise DuplicateParam(f"duplicate param {p.name!r} in unit {name!r}")
            seen_params.add(p.name)
        self.name = name
        self.params: tuple[Param, ...] = tuple(norm)
        self.sections: tuple[Section, ...] = tuple(sections)
        self.joiner = joiner
        self.markers: Markers = _freeze_markers(markers, f"unit {name!r}")  # never hashed

        param_names = frozenset(seen_params)
        problems: list[PeisinoeError] = []
        seen_sections: set[str] = set()
        for section in self.sections:
            if section.name in seen_sections:
                problems.append(
                    DuplicateSection(f"two sections named {section.name!r} in unit {name!r}")
                )
            seen_sections.add(section.name)
            problems.extend(
                _collect_scope_problems(section, param_names, f"{name} > {section.name}")
            )
        if len(problems) == 1:
            raise problems[0]
        if problems:
            raise BuildValidationError(problems)

    @cached_property
    def sha(self) -> str:
        params = sorted(
            ([p.name, _default_canonical(p.default)] for p in self.params),
            key=lambda kv: str(kv[0]),
        )
        return hash_value(
            "unit",
            {
                "name": self.name,
                "joiner": self.joiner,
                "params": params,
                "sections": [s.sha for s in self.sections],
            },
        )

    def full_version(self) -> str:
        """Whole-design id — the node sha over the entire template space.

        Raises :class:`~peisinoe_core.errors.UnhashableContent` if any
        reachable :class:`~peisinoe_core.content.Ref` lacks a fingerprint.
        """
        return self.sha

    def resolve(
        self,
        inputs: Mapping[str, InputValue | Sensitive] | None = None,
        *,
        observer: Observer | None = None,
    ) -> ResolvedPrompt:
        from .resolve import resolve_unit

        return resolve_unit(self, dict(inputs or {}), observer=observer)

    def required_inputs(self) -> list[str]:
        """Param names that must be provided (no default) — what a caller must supply."""
        return sorted(p.name for p in self.params if p.default is None)

    def enumerate_selections(self) -> Iterator[dict[str, str]]:
        """Every combination of Select case keys, as ``{path: case_key}``.

        Cartesian over all Selects (including those in chosen cases and
        child units) — exponential, hence a generator and opt-in.
        """
        return iter(_enum_unit(self, self.name))

    def enumerate_reachable(
        self,
        domains: Mapping[str, Sequence[Value]] | None = None,
        *,
        base: Mapping[str, InputValue] | None = None,
        auto_selects: bool = True,
    ) -> list[ReachableConfig]:
        """Distinct *reachable* configurations, deduped by ``structure_hash``.

        Enumerates over input **values** (not Selects), so correlated Selects
        do not over-generate. Select param domains are auto-derived from their
        case keys (``auto_selects``); supply ``domains`` for ``Arrange`` and
        value-based params (an ``Arrange`` param without a domain raises). Each
        result carries the inputs that produce it — resolve and run them.
        """
        selects, arranges = _selectable_params(self, {})
        dom = _merge_domains(selects, domains, auto_selects)
        nbase = {k: normalize_value(v) for k, v in (base or {}).items()}
        _require_arrange_domains(arranges, dom, nbase)
        filler = {
            p.name: ""
            for p in self.params
            if p.default is None and p.name not in dom and p.name not in nbase
        }
        return _reachable(self.resolve, dom, nbase, filler)

    def to_dict(self) -> dict[str, object]:
        from .serialize import unit_to_dict

        return unit_to_dict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Unit:
        from .serialize import unit_from_dict

        return unit_from_dict(data)

    def __repr__(self) -> str:
        return f"Unit(name={self.name!r}, sections={[s.name for s in self.sections]})"


class MessageSpec:
    """One message: an optional role/label plus a unit and its bind.

    ``role`` is any free string (chat conventions: ``system``/``user``/
    ``assistant``) or ``None`` for a role-less message; the core never interprets
    it. Renders to one message.
    """

    def __init__(
        self,
        role: Role,
        unit: Unit,
        bind: Mapping[str, InputValue] | None = None,
        markers: Markers | None = None,
    ) -> None:
        self.role: Role = role
        self.unit = unit
        self.bind: Mapping[str, Value] = MappingProxyType(
            {k: normalize_value(v) for k, v in (bind or {}).items()}
        )
        self.markers: Markers = _freeze_markers(markers, f"MessageSpec[{role}]")  # never hashed
        validate_bind_coverage(unit, self.bind, who=f"MessageSpec[{role}]")

    @cached_property
    def sha(self) -> str:
        return hash_value(
            "message",
            {"role": self.role, "unit": self.unit.sha, "bind": _bind_canonical(self.bind)},
        )

    def __repr__(self) -> str:
        return f"MessageSpec(role={self.role!r}, unit={self.unit.name!r})"


class Assembly:
    """An ordered list of message specs. Where roles live.

    ``params`` declare assembly-level defaults/taint for the inputs referenced by
    message binds (binds otherwise *swallow* unit defaults — binding
    ``mode: "{{mode}}"`` re-exposes ``mode`` as required even when the unit
    declared a default). Defaults are hashed; ``markers`` are not.
    """

    def __init__(
        self,
        name: str,
        messages: Sequence[MessageSpec],
        params: Sequence[Param | str] = (),
        markers: Markers | None = None,
    ) -> None:
        if not name:
            raise ValueError("Assembly name must be non-empty")
        if not messages:
            raise ValueError(f"Assembly {name!r} must have at least one message")
        norm: list[Param] = [Param(p) if isinstance(p, str) else p for p in params]
        seen: set[str] = set()
        for p in norm:
            if p.name in seen:
                raise DuplicateParam(f"duplicate param {p.name!r} in assembly {name!r}")
            seen.add(p.name)
        self.name = name
        self.messages: tuple[MessageSpec, ...] = tuple(messages)
        self.params: tuple[Param, ...] = tuple(norm)
        self.markers: Markers = _freeze_markers(markers, f"assembly {name!r}")  # never hashed

    @cached_property
    def sha(self) -> str:
        payload: dict[str, object] = {
            "name": self.name,
            "messages": [m.sha for m in self.messages],
        }
        if self.params:  # omitted when empty so pre-params assemblies hash unchanged
            payload["params"] = sorted(
                ([p.name, _default_canonical(p.default)] for p in self.params),
                key=lambda kv: str(kv[0]),
            )
        return hash_value("assembly", payload)

    def full_version(self) -> str:
        return self.sha

    def resolve(
        self,
        inputs: Mapping[str, InputValue | Sensitive] | None = None,
        *,
        observer: Observer | None = None,
    ) -> ResolvedPrompt:
        from .resolve import resolve_assembly

        return resolve_assembly(self, dict(inputs or {}), observer=observer)

    def required_inputs(self) -> list[str]:
        """Input names the message binds reference — all required to resolve."""
        referenced: set[str] = set()
        for m in self.messages:
            for expr in m.bind.values():
                if isinstance(expr, str):
                    referenced.update(extract_placeholders(expr))
        return sorted(referenced)

    def enumerate_selections(self) -> Iterator[dict[str, str]]:
        groups = [
            _enum_unit(m.unit, f"[{i}:{m.role}] {m.unit.name}")
            for i, m in enumerate(self.messages)
        ]
        return iter(_product(groups))

    def enumerate_reachable(
        self,
        domains: Mapping[str, Sequence[Value]] | None = None,
        *,
        base: Mapping[str, InputValue] | None = None,
        auto_selects: bool = True,
    ) -> list[ReachableConfig]:
        """Distinct reachable configurations of the assembly (see ``Unit``)."""
        selects: dict[str, set[str]] = {}
        arranges: set[str] = set()
        referenced: set[str] = set()
        for m in self.messages:
            remap = _bind_remap(m.unit, m.bind, {})
            msel, marr = _selectable_params(m.unit, remap)
            for name, keys in msel.items():
                selects.setdefault(name, set()).update(keys)
            arranges.update(marr)
            for expr in m.bind.values():
                if isinstance(expr, str):
                    referenced.update(extract_placeholders(expr))
        dom = _merge_domains(selects, domains, auto_selects)
        nbase = {k: normalize_value(v) for k, v in (base or {}).items()}
        _require_arrange_domains(arranges, dom, nbase)
        filler = {n: "" for n in referenced if n not in dom and n not in nbase}
        return _reachable(self.resolve, dom, nbase, filler)

    def to_dict(self) -> dict[str, object]:
        from .serialize import assembly_to_dict

        return assembly_to_dict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Assembly:
        from .serialize import assembly_from_dict

        return assembly_from_dict(data)

    def __repr__(self) -> str:
        return f"Assembly(name={self.name!r}, messages={len(self.messages)})"


# --- enumerate_selections helpers ------------------------------------------


def _enum_section(section: Section, spath: str) -> list[dict[str, str]]:
    if isinstance(section, Static):
        return [{}]
    if isinstance(section, Arrange):
        # The reachable space of an Arrange is ordered subsets (factorial), so
        # structural enumeration does not expand it — use input-driven (reachable)
        # enumeration for Arrange instead.
        return [{}]
    if isinstance(section, Child):
        return _enum_unit(section.unit, spath)
    # Select
    out: list[dict[str, str]] = []
    for key, case in section.cases.items():
        for sub in _enum_section(case, f"{spath} > {key}"):
            out.append({spath: key, **sub})
    return out


def _enum_unit(unit: Unit, upath: str) -> list[dict[str, str]]:
    groups = [_enum_section(sec, f"{upath} > {sec.name}") for sec in unit.sections]
    return _product(groups)


def _product(groups: list[list[dict[str, str]]]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = [{}]
    for group in groups:
        result = [{**r, **g} for r in result for g in group]
    return result


# --- enumerate_reachable ----------------------------------------------------


@dataclass(frozen=True)
class ReachableConfig:
    """One distinct reachable configuration of a template.

    ``structure_hash`` is the attribution key; ``inputs`` are values that
    produce it (resolve and run them); ``selections`` is the human-readable
    branch/order picture.
    """

    structure_hash: str
    selections: dict[str, str | list[str]]
    inputs: dict[str, Value]
    tags: frozenset[str]  # opaque labels reachable in this config (for eval targeting)


def _bind_remap(
    unit: Unit, bind: Mapping[str, Value], remap: Mapping[str, str | None]
) -> dict[str, str | None]:
    """Map a child/message unit's params to the top-level input that drives them.

    A whole-placeholder bind (``{{x}}``) forwards an input, so it traces up;
    anything else (literal, embedded, default) is fixed → ``None``.
    """
    out: dict[str, str | None] = {}
    for p in unit.params:
        expr = bind.get(p.name)
        if isinstance(expr, str):
            whole = whole_placeholder(expr)
            out[p.name] = remap.get(whole, whole) if whole is not None else None
        else:
            out[p.name] = None
    return out


def _selectable_params(
    unit: Unit, remap: Mapping[str, str | None]
) -> tuple[dict[str, set[str]], set[str]]:
    """Top-level params that drive Selects (→ case keys) and Arranges, traced
    through child binds. ``remap`` maps this unit's params to top-level inputs
    ({} = identity, for the top unit)."""
    selects: dict[str, set[str]] = {}
    arranges: set[str] = set()

    def visit(section: Section) -> None:
        if isinstance(section, Select):
            top = remap.get(section.on, section.on)
            if top is not None:
                selects.setdefault(top, set()).update(section.cases)
            for case in section.cases.values():
                visit(case)
        elif isinstance(section, Arrange):
            top = remap.get(section.on, section.on)
            if top is not None:
                arranges.add(top)
            for item in section.items.values():
                visit(item)
        elif isinstance(section, Child):
            cremap = _bind_remap(section.unit, section.bind, remap)
            csel, carr = _selectable_params(section.unit, cremap)
            for name, keys in csel.items():
                selects.setdefault(name, set()).update(keys)
            arranges.update(carr)

    for section in unit.sections:
        visit(section)
    return selects, arranges


def _merge_domains(
    selects: dict[str, set[str]],
    domains: Mapping[str, Sequence[Value]] | None,
    auto_selects: bool,
) -> dict[str, list[Value]]:
    dom: dict[str, list[Value]] = {}
    if auto_selects:
        for name, keys in selects.items():
            dom[name] = sorted(keys)  # type: ignore[assignment]
    if domains:
        for name, values in domains.items():
            dom[name] = list(values)
    return dom


def _require_arrange_domains(
    arranges: set[str], dom: Mapping[str, object], base: Mapping[str, object]
) -> None:
    for ap in sorted(arranges):
        if ap not in dom and ap not in base:
            raise ValueError(
                f"enumerate_reachable: Arrange param {ap!r} needs a domain (its space is "
                f"factorial; pass domains={{{ap!r}: [...]}})"
            )


def _reachable(
    resolve_fn: Callable[[Mapping[str, Value]], ResolvedPrompt],
    dom: Mapping[str, Sequence[Value]],
    base: Mapping[str, Value],
    filler: Mapping[str, Value],
) -> list[ReachableConfig]:
    keys = list(dom)
    combos = itertools.product(*(dom[k] for k in keys)) if keys else [()]
    out: dict[str, ReachableConfig] = {}
    for combo in combos:
        inputs: dict[str, Value] = {**filler, **base, **dict(zip(keys, combo, strict=True))}
        r = resolve_fn(inputs)
        out.setdefault(
            r.structure_hash,
            ReachableConfig(r.structure_hash, dict(r.selections), inputs, r.tags),
        )
    return list(out.values())
