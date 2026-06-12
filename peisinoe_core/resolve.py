"""Resolution — apply inputs to a template, producing a ``ResolvedPrompt``.

Resolution picks every :class:`~peisinoe_core.sections.Select` branch,
binds each unit's scope, fills :class:`~peisinoe_core.content.Input` holes,
and substitutes ``{{placeholders}}`` — everything that needs input
*values* but no I/O. Loading bytes is deferred to materialization.

The resolved tree (the ``R*`` nodes below) is the shared data structure
that :mod:`peisinoe_core.materialize` walks and that the two identity
hashes are computed over:

* ``structure_hash`` — the resolved path with literal text + holes, values
  excluded (the attribution key; stable across input values).
* ``instance_hash`` — the resolved path with substitutions applied and
  values included (the cache key).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from .canonical import canonical_encode
from .content import Blob, Input, Ref, Text, Value
from .errors import (
    InvalidInputType,
    MissingInput,
    NoCaseMatched,
    PlaceholderTypeError,
    PlaceholderUnbound,
    UnhashableContent,
    UnknownInput,
    UnselectableInput,
)
from .hashing import node_hash
from .observe import BranchSelected, Observer, ResolveBegan, Resolved
from .sections import Child, Section, Static
from .templating import PLACEHOLDER_RE, extract_placeholders, whole_placeholder

if TYPE_CHECKING:
    from .materialize import Message
    from .unit import Assembly, Unit


# --- Resolved tree nodes ----------------------------------------------------


@dataclass(frozen=True)
class RText:
    """Resolved text: the template literal, plus its substituted value."""

    literal: str
    raw: bool
    value: str

    def struct(self) -> object:
        return {"text": [self.literal, 1 if self.raw else 0]}

    def inst(self) -> object:
        return {"text": self.value}


@dataclass(frozen=True)
class RBlob:
    blob: Blob

    def struct(self) -> object:
        return {"blob": self.blob.fingerprint}

    def inst(self) -> object:
        return {"blob": self.blob.fingerprint}


@dataclass(frozen=True)
class RRef:
    ref: Ref

    def _fp(self) -> str:
        if self.ref.fingerprint is None:
            raise UnhashableContent(
                f"Ref to {self.ref.uri!r} has no fingerprint; cannot hash without loading"
            )
        return self.ref.fingerprint

    def struct(self) -> object:
        return {"ref": [self.ref.media_type, self._fp()]}

    def inst(self) -> object:
        return {"ref": [self.ref.media_type, self._fp()]}


@dataclass(frozen=True)
class RInput:
    """A filled input hole: structure is the hole; instance is the value."""

    param: str
    node: RLeaf

    def struct(self) -> object:
        return {"input": self.param}

    def inst(self) -> object:
        return {"in": self.node.inst()}


@dataclass(frozen=True)
class RUnit:
    name: str
    joiner: str
    children: tuple[RNode, ...]

    def struct(self) -> object:
        return {"unit": [self.name, self.joiner, [c.struct() for c in self.children]]}

    def inst(self) -> object:
        return {"unit": [self.name, self.joiner, [c.inst() for c in self.children]]}


RLeaf = RText | RBlob | RRef
RNode = RText | RBlob | RRef | RInput | RUnit


# --- Resolution -------------------------------------------------------------


def _check_value(name: str, v: object, where: str) -> Value:
    if isinstance(v, bool):
        raise InvalidInputType(
            f"input {name!r} is a bool; use int 0/1 or a string", section_path=where
        )
    if isinstance(v, float):
        raise InvalidInputType(
            f"input {name!r} is a float; pass decimals as strings", section_path=where
        )
    if not isinstance(v, (str, int, Blob, Ref)):
        raise InvalidInputType(
            f"input {name!r} has unsupported type {type(v).__name__}", section_path=where
        )
    return v


def _substitute(text: str, scope: Mapping[str, Value], path: str) -> str:
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in scope:
            raise PlaceholderUnbound(f"placeholder {{{{{name}}}}} is unbound", section_path=path)
        v = scope[name]
        if isinstance(v, (Blob, Ref)):
            raise PlaceholderTypeError(
                f"placeholder {{{{{name}}}}} is embedded in text but bound to "
                f"{type(v).__name__}; only scalars can be substituted into text",
                section_path=path,
            )
        return str(v)

    return PLACEHOLDER_RE.sub(repl, text)


def _resolve_bind_value(expr: Value, scope: Mapping[str, Value], path: str) -> Value:
    if isinstance(expr, str):
        whole = whole_placeholder(expr)
        if whole is not None:
            if whole not in scope:
                raise PlaceholderUnbound(
                    f"bind references unbound param {whole!r}", section_path=path
                )
            return scope[whole]  # forward with type intact
        return _substitute(expr, scope, path)
    return expr


class _Resolver:
    def __init__(self, observer: Observer | None) -> None:
        self.selections: dict[str, str] = {}
        self.observer = observer

    def child_scope(self, unit: Unit, bind: Mapping[str, Value], scope: Mapping[str, Value],
                    path: str) -> dict[str, Value]:
        out: dict[str, Value] = {}
        for p in unit.params:
            if p.name in bind:
                out[p.name] = _resolve_bind_value(bind[p.name], scope, path)
            else:
                # coverage guarantees required params are bound; this is a default
                out[p.name] = p.default  # type: ignore[assignment]
        return out

    def resolve_part(self, part: object, scope: Mapping[str, Value], path: str) -> RNode:
        if isinstance(part, Text):
            if part.raw:
                return RText(part.text, True, part.text)
            return RText(part.text, False, _substitute(part.text, scope, path))
        if isinstance(part, Blob):
            return RBlob(part)
        if isinstance(part, Ref):
            return RRef(part)
        if isinstance(part, Input):
            if part.param not in scope:
                raise PlaceholderUnbound(
                    f"Input references unbound param {part.param!r}", section_path=path
                )
            v = scope[part.param]
            if isinstance(v, Blob):
                return RInput(part.param, RBlob(v))
            if isinstance(v, Ref):
                return RInput(part.param, RRef(v))
            return RInput(part.param, RText("", True, str(v)))
        raise TypeError(f"unknown content part: {type(part).__name__}")  # pragma: no cover

    def resolve_section(
        self, section: Section, scope: Mapping[str, Value], path: str
    ) -> list[RNode]:
        if isinstance(section, Static):
            return [self.resolve_part(p, scope, path) for p in section.parts]
        if isinstance(section, Child):
            cscope = self.child_scope(section.unit, section.bind, scope, path)
            return [self.resolve_unit(section.unit, cscope, path)]
        # Select
        on = section.on
        if on not in scope:
            raise PlaceholderUnbound(f"Select selects on unbound param {on!r}", section_path=path)
        value = scope[on]
        if isinstance(value, (Blob, Ref)):
            raise UnselectableInput(
                f"Select {section.name!r} selects on {type(value).__name__}; "
                f"only scalars can be branch keys",
                section_path=path,
            )
        key = str(value)
        if key in section.cases:
            chosen = key
        elif section.default is not None:
            chosen = section.default
        else:
            raise NoCaseMatched(
                f"Select {section.name!r} got {key!r}, no matching case and no default",
                section_path=path,
            )
        self.selections[path] = chosen
        if self.observer is not None:
            self.observer.on_event(BranchSelected(section_path=path, on=on, case_key=chosen))
        return self.resolve_section(section.cases[chosen], scope, f"{path} > {chosen}")

    def resolve_unit(self, unit: Unit, scope: Mapping[str, Value], path: str) -> RUnit:
        children: list[RNode] = []
        for section in unit.sections:
            children.extend(self.resolve_section(section, scope, f"{path} > {section.name}"))
        return RUnit(unit.name, unit.joiner, tuple(children))


def _validate_inputs(
    param_names: set[str], inputs: Mapping[str, Value], where: str
) -> dict[str, Value]:
    checked: dict[str, Value] = {}
    for name, v in inputs.items():
        if name not in param_names:
            raise UnknownInput(
                f"input {name!r} is not a declared param of this template", section_path=where
            )
        checked[name] = _check_value(name, v, where)
    return checked


def resolve_unit(
    unit: Unit, inputs: Mapping[str, Value], *, observer: Observer | None = None
) -> ResolvedPrompt:
    param_names = {p.name for p in unit.params}
    checked = _validate_inputs(param_names, inputs, unit.name)
    for p in unit.params:
        if p.default is None and p.name not in checked:
            raise MissingInput(
                f"required param {p.name!r} of unit {unit.name!r} was not provided",
                section_path=unit.name,
            )
    scope: dict[str, Value] = {}
    for p in unit.params:
        scope[p.name] = checked.get(p.name, p.default)  # type: ignore[assignment]

    if observer is not None:
        observer.on_event(ResolveBegan(name=unit.name, input_names=tuple(sorted(checked))))
    r = _Resolver(observer)
    root = r.resolve_unit(unit, scope, unit.name)
    rp = ResolvedPrompt(unit.name, ((None, root),), dict(r.selections), dict(checked))
    _emit_resolved(observer, rp)
    return rp


def resolve_assembly(
    assembly: Assembly, inputs: Mapping[str, Value], *, observer: Observer | None = None
) -> ResolvedPrompt:
    # Effective input names = those referenced by message binds.
    referenced: set[str] = set()
    for m in assembly.messages:
        for expr in m.bind.values():
            if isinstance(expr, str):
                referenced.update(extract_placeholders(expr))
    checked = _validate_inputs(referenced, inputs, assembly.name)

    if observer is not None:
        observer.on_event(ResolveBegan(name=assembly.name, input_names=tuple(sorted(checked))))
    r = _Resolver(observer)
    messages: list[tuple[str | None, RUnit]] = []
    for i, m in enumerate(assembly.messages):
        path = f"[{i}:{m.role}] {m.unit.name}"
        cscope = r.child_scope(m.unit, m.bind, checked, path)
        messages.append((m.role, r.resolve_unit(m.unit, cscope, path)))
    rp = ResolvedPrompt(assembly.name, tuple(messages), dict(r.selections), dict(checked))
    _emit_resolved(observer, rp)
    return rp


def _emit_resolved(observer: Observer | None, rp: ResolvedPrompt) -> None:
    if observer is None:
        return
    try:
        sh: str | None = rp.structure_hash
    except UnhashableContent:
        sh = None
    observer.on_event(Resolved(name=rp.name, structure_hash=sh, instance_hash=None))


# --- ResolvedPrompt ---------------------------------------------------------


class ResolvedPrompt:
    """A frozen, resolved prompt: messages of resolved nodes, plus identity.

    ``materialize()`` (loading + rendering) lives in
    :mod:`peisinoe_core.materialize`; ``to_dict``/``from_dict`` in
    :mod:`peisinoe_core.serialize`.
    """

    def __init__(
        self,
        name: str,
        messages: tuple[tuple[str | None, RUnit], ...],
        selections: dict[str, str],
        inputs: dict[str, Value],
    ) -> None:
        self.name = name
        self.messages = messages
        self.selections = selections
        self.inputs = inputs

    @cached_property
    def structure_hash(self) -> str:
        payload = [[role, root.struct()] for role, root in self.messages]
        return node_hash("structure", canonical_encode(payload))

    @cached_property
    def instance_hash(self) -> str:
        payload = [[role, root.inst()] for role, root in self.messages]
        return node_hash("instance", canonical_encode(payload))

    @property
    def meta(self) -> dict[str, object]:
        out: dict[str, object] = {
            "name": self.name,
            "selections": dict(self.selections),
            "input_names": sorted(self.inputs),
        }
        try:
            out["structure_hash"] = self.structure_hash
            out["instance_hash"] = self.instance_hash
        except UnhashableContent:
            out["structure_hash"] = None
            out["instance_hash"] = None
        return out

    def materialize(
        self,
        *,
        policy: str = "eager",
        source: object | None = None,
        observer: Observer | None = None,
    ) -> tuple[Message, ...]:
        from .materialize import materialize

        return materialize(self, policy=policy, source=source, observer=observer)

    def materialize_text(self) -> str:
        from .materialize import materialize_text

        return materialize_text(self)

    def to_dict(self) -> dict[str, object]:
        from .serialize import resolved_to_dict

        return resolved_to_dict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ResolvedPrompt:
        from .serialize import resolved_from_dict

        return resolved_from_dict(data)

    def __repr__(self) -> str:
        return f"ResolvedPrompt(name={self.name!r}, messages={len(self.messages)})"
