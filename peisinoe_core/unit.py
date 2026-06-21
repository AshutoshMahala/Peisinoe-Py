"""Units and assemblies — the composable templates.

A :class:`Unit` is a named, ordered list of sections with declared params
— a complete, usable prompt on its own. An :class:`Assembly` arranges
units into role-tagged messages (roles live *only* here). Both validate at
construction and expose ``.sha`` / ``full_version()``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from functools import cached_property
from typing import TYPE_CHECKING, Literal

from .content import Input, Text, Value
from .errors import DuplicateSection, UndeclaredPlaceholder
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
from .templating import extract_placeholders

if TYPE_CHECKING:
    from .resolve import ResolvedPrompt

Role = Literal["system", "user", "assistant"]
_ROLES = ("system", "user", "assistant")


def _validate_scope(section: Section, params: frozenset[str], path: str) -> None:
    """Every placeholder / Input / Select-`on` must reference a declared param."""
    if isinstance(section, Static):
        for part in section.parts:
            if isinstance(part, Text) and not part.raw:
                for name in extract_placeholders(part.text):
                    if name not in params:
                        raise UndeclaredPlaceholder(
                            f"placeholder {{{{{name}}}}} is not a declared param",
                            section_path=path,
                        )
            elif isinstance(part, Input) and part.param not in params:
                raise UndeclaredPlaceholder(
                    f"Input references undeclared param {part.param!r}",
                    section_path=path,
                )
    elif isinstance(section, Select):
        if section.on not in params:
            raise UndeclaredPlaceholder(
                f"Select selects on undeclared param {section.on!r}", section_path=path
            )
        for key, case in section.cases.items():
            _validate_scope(case, params, f"{path} > {key}")
    elif isinstance(section, Arrange):
        if section.on not in params:
            raise UndeclaredPlaceholder(
                f"Arrange selects on undeclared param {section.on!r}", section_path=path
            )
        for key, item in section.items.items():
            _validate_scope(item, params, f"{path} > {key}")
    elif isinstance(section, Child):
        for value in section.bind.values():
            if isinstance(value, str):
                for name in extract_placeholders(value):
                    if name not in params:
                        raise UndeclaredPlaceholder(
                            f"bind value references undeclared param {name!r}",
                            section_path=path,
                        )


class Unit:
    """A named, ordered composition of sections with declared params."""

    def __init__(
        self,
        name: str,
        params: Sequence[Param | str] = (),
        sections: Sequence[Section] = (),
        joiner: str = "\n\n",
    ) -> None:
        if not name:
            raise ValueError("Unit name must be non-empty")
        norm: list[Param] = [Param(p) if isinstance(p, str) else p for p in params]
        seen_params: set[str] = set()
        for p in norm:
            if p.name in seen_params:
                raise ValueError(f"duplicate param {p.name!r} in unit {name!r}")
            seen_params.add(p.name)
        self.name = name
        self.params: tuple[Param, ...] = tuple(norm)
        self.sections: tuple[Section, ...] = tuple(sections)
        self.joiner = joiner

        param_names = frozenset(seen_params)
        seen_sections: set[str] = set()
        for section in self.sections:
            if section.name in seen_sections:
                raise DuplicateSection(
                    f"two sections named {section.name!r} in unit {name!r}"
                )
            seen_sections.add(section.name)
            _validate_scope(section, param_names, f"{name} > {section.name}")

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
        inputs: Mapping[str, Value | Sensitive] | None = None,
        *,
        observer: Observer | None = None,
    ) -> ResolvedPrompt:
        from .resolve import resolve_unit

        return resolve_unit(self, dict(inputs or {}), observer=observer)

    def enumerate_selections(self) -> Iterator[dict[str, str]]:
        """Every combination of Select case keys, as ``{path: case_key}``.

        Cartesian over all Selects (including those in chosen cases and
        child units) — exponential, hence a generator and opt-in.
        """
        return iter(_enum_unit(self, self.name))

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
    """One message: a role plus a unit and its bind. Renders to one message."""

    def __init__(self, role: Role, unit: Unit, bind: Mapping[str, Value] | None = None) -> None:
        if role not in _ROLES:
            raise ValueError(f"role must be one of {_ROLES}, got {role!r}")
        self.role: Role = role
        self.unit = unit
        self.bind: dict[str, Value] = dict(bind or {})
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
    """An ordered list of message specs. Where roles live."""

    def __init__(self, name: str, messages: Sequence[MessageSpec]) -> None:
        if not name:
            raise ValueError("Assembly name must be non-empty")
        if not messages:
            raise ValueError(f"Assembly {name!r} must have at least one message")
        self.name = name
        self.messages: tuple[MessageSpec, ...] = tuple(messages)

    @cached_property
    def sha(self) -> str:
        return hash_value(
            "assembly",
            {"name": self.name, "messages": [m.sha for m in self.messages]},
        )

    def full_version(self) -> str:
        return self.sha

    def resolve(
        self,
        inputs: Mapping[str, Value | Sensitive] | None = None,
        *,
        observer: Observer | None = None,
    ) -> ResolvedPrompt:
        from .resolve import resolve_assembly

        return resolve_assembly(self, dict(inputs or {}), observer=observer)

    def enumerate_selections(self) -> Iterator[dict[str, str]]:
        groups = [
            _enum_unit(m.unit, f"[{i}:{m.role}] {m.unit.name}")
            for i, m in enumerate(self.messages)
        ]
        return iter(_product(groups))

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
