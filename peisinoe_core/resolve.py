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

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING

from .canonical import canonical_encode
from .content import Blob, Input, InputValue, Ref, Segment, Text, Value, normalize_value
from .errors import (
    InputValidationError,
    InvalidInputType,
    InvalidSpan,
    MissingInput,
    NoCaseMatched,
    PeisinoeError,
    PlaceholderTypeError,
    PlaceholderUnbound,
    UnhashableContent,
    UnknownArrangeKey,
    UnknownInput,
    UnselectableInput,
    name_hint,
)
from .hashing import node_hash
from .observe import BranchSelected, Observer, ResolveBegan, Resolved
from .redaction import Sensitive
from .sections import Arrange, Child, Section, Static
from .templating import PLACEHOLDER_RE, extract_placeholders, whole_placeholder

if TYPE_CHECKING:
    from .materialize import Message
    from .unit import Assembly, Unit


# --- Resolved tree nodes ----------------------------------------------------


@dataclass(frozen=True)
class RText:
    """Resolved text: the template literal plus its substituted *segments*.

    ``segments`` keeps each substituted value as its own span (with taint), so
    redaction can target just the value. ``value`` — the joined string — is
    derived, so the hashes are unchanged by the split.
    """

    literal: str
    raw: bool
    segments: tuple[Segment, ...]

    @property
    def value(self) -> str:
        return "".join(s.text for s in self.segments)

    def struct(self) -> object:
        return {"text": [self.literal, 1 if self.raw else 0]}

    def inst(self) -> object:
        return {"text": self.value}


@dataclass(frozen=True)
class RBlob:
    blob: Blob
    sensitive: bool = False  # per-occurrence taint; not in struct/inst (out of hash)

    def struct(self) -> object:
        return {"blob": self.blob.fingerprint}

    def inst(self) -> object:
        return {"blob": self.blob.fingerprint}


@dataclass(frozen=True)
class RRef:
    ref: Ref
    sensitive: bool = False  # per-occurrence taint; not in struct/inst (out of hash)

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
class RInputSeq:
    """An input hole filled by an ordered binary sequence (N Blob/Ref leaves).

    ``struct()`` is IDENTICAL to :class:`RInput` — the hole is the hole; how
    many values fill it is instance data, so 1-vs-N shares ``structure_hash``
    (and ``full_version()``, which never sees values). ``inst()`` is a JSON
    *array* where the single case is an *object* — disjoint encodings, so
    every pre-existing hash is unchanged by construction. Array order is
    hashed: ordinal binding ("the first image") is part of the instance.
    """

    param: str
    nodes: tuple[RBlob | RRef, ...]

    def struct(self) -> object:
        return {"input": self.param}

    def inst(self) -> object:
        return {"in": [n.inst() for n in self.nodes]}


@dataclass(frozen=True)
class RUnit:
    name: str
    joiner: str
    children: tuple[RNode, ...]

    def struct(self) -> object:
        return {"unit": [self.name, self.joiner, [c.struct() for c in self.children]]}

    def inst(self) -> object:
        return {"unit": [self.name, self.joiner, [c.inst() for c in self.children]]}


_EMPTY_MARKERS: Mapping[str, str | int | bool] = MappingProxyType({})

RLeaf = RText | RBlob | RRef
RNode = RText | RBlob | RRef | RInput | RInputSeq | RUnit


# --- Resolution -------------------------------------------------------------


@dataclass(frozen=True)
class _Binary:
    """A binary scope value (Blob/Ref) plus its taint — internal to resolution."""

    value: Blob | Ref
    sensitive: bool = False


@dataclass(frozen=True)
class _Seq:
    """An ordered list of Arrange item keys plus taint — internal to resolution.

    Keys are structure, never content, so there is nothing to redact in a
    message; the taint only keeps an unknown key out of a diagnostic.
    """

    keys: tuple[str, ...]
    sensitive: bool = False


@dataclass(frozen=True)
class _BinarySeq:
    """An ordered binary sequence (Blob/Ref leaves) plus taint — fills one Input."""

    values: tuple[Blob | Ref, ...]
    sensitive: bool = False


# A resolution frame maps each param to its resolved value: text is a tuple of
# Segments (taint per span, survives binds); binary is a _Binary (Blob/Ref +
# taint); a key list is a _Seq (for Arrange); an ordered list of binaries is a
# _BinarySeq (fills one Input hole as N parts). Taint lives in the value —
# there is no separate taint set.
ScopeValue = tuple[Segment, ...] | _Binary | _Seq | _BinarySeq
Scope = Mapping[str, ScopeValue]

# Call-time marks by input name: the spans of a text value, or None for all of
# it. An unmarked input has no entry.
_Spans = tuple[tuple[int, int], ...]
_Marks = Mapping[str, _Spans | None]


def _is_binary_tuple(value: tuple[object, ...]) -> bool:
    """A non-empty tuple of Blob/Ref only — the ordered-binary-sequence shape.

    ``[]`` is NOT this shape: an empty list keeps its existing meaning (an
    empty Arrange key selection), so dispatch stays context-independent.
    """
    return bool(value) and all(isinstance(x, (Blob, Ref)) for x in value)


def _to_scope_value(value: InputValue, param: str | None, tainted: bool) -> ScopeValue:
    """Wrap a raw input/default value as a scope value."""
    value = normalize_value(value)  # caller lists -> immutable tuples
    if isinstance(value, (Blob, Ref)):
        return _Binary(value, tainted)
    if isinstance(value, tuple):
        if _is_binary_tuple(value):
            return _BinarySeq(value, tainted)
        return _Seq(value, tainted)  # an Arrange key list
    return (Segment(str(value), tainted, param),)


def _input_scope_value(
    value: InputValue, param: str, declared: bool, marks: _Marks
) -> ScopeValue:
    """Wrap a checked input, with the taint its param declares or its call marked."""
    spans = marks.get(param, ())
    if declared or spans is None:
        return _to_scope_value(value, param, True)
    if spans:
        return _mark_spans(str(value), spans, param)  # only text has spans (checked)
    return _to_scope_value(value, param, False)


def _mark_spans(text: str, spans: _Spans, param: str) -> tuple[Segment, ...]:
    """Split ``text`` where its taint changes: each marked run is one segment."""
    runs: list[list[int]] = []
    for start, end in sorted((start, end) for start, end in spans):
        if start == end:
            continue
        if runs and start <= runs[-1][1]:  # overlaps or touches the run before it
            runs[-1][1] = max(end, runs[-1][1])
        else:
            runs.append([start, end])
    segs: list[Segment] = []
    pos = 0
    for start, end in runs:
        if pos < start:
            segs.append(Segment(text[pos:start], False, param))
        segs.append(Segment(text[start:end], True, param))
        pos = end
    if pos < len(text) or not segs:
        segs.append(Segment(text[pos:], False, param))
    return tuple(segs)


def _mark_sensitive(val: ScopeValue) -> ScopeValue:
    """Taint a scope value, preserving structure (source param / binary value)."""
    if isinstance(val, _Binary):
        return _Binary(val.value, True)
    if isinstance(val, _BinarySeq):
        return _BinarySeq(val.values, True)  # taint applies to every leaf
    if isinstance(val, _Seq):
        return _Seq(val.keys, True)
    return tuple(Segment(s.text, True, s.param) for s in val)


def _kind_of(val: _Binary | _Seq | _BinarySeq) -> str:
    """A human word for a non-text scope value, for diagnostics."""
    if isinstance(val, _Binary):
        return type(val.value).__name__
    if isinstance(val, _BinarySeq):
        return "a binary list"
    return "list"


def _check_value(name: str, v: object, where: str) -> Value:
    if isinstance(v, bool):
        raise InvalidInputType(
            f"input {name!r} is a bool; use int 0/1 or a string", section_path=where
        )
    if isinstance(v, float):
        raise InvalidInputType(
            f"input {name!r} is a float; pass decimals as strings", section_path=where
        )
    if isinstance(v, (list, tuple)):
        t = tuple(v)
        if _is_binary_tuple(t):  # an ordered binary sequence → fills one Input hole
            return t
        if all(isinstance(x, str) for x in t):  # Arrange item keys ([] stays here)
            return t
        raise InvalidInputType(
            f"input {name!r} is a mixed list; a list is either all strings "
            f"(Arrange keys) or all Blob/Ref (an ordered binary sequence)",
            section_path=where,
        )
    if not isinstance(v, (str, int, Blob, Ref)):
        raise InvalidInputType(
            f"input {name!r} has unsupported type {type(v).__name__}", section_path=where
        )
    return v


def _check_spans(name: str, value: Value, spans: _Spans | None, where: str) -> None:
    """Raise if a span cannot mark ``value``. Never shows the value."""
    if not spans:
        return
    if not isinstance(value, str):
        raise InvalidSpan(
            f"input {name!r} is not text, so it can only be marked whole", section_path=where
        )
    for span in spans:
        if (
            not isinstance(span, (tuple, list))
            or len(span) != 2
            or any(isinstance(x, bool) or not isinstance(x, int) for x in span)
        ):
            raise InvalidSpan(
                f"input {name!r}: a span is a (start, end) pair of ints", section_path=where
            )
        start, end = span
        if not 0 <= start <= end <= len(value):
            raise InvalidSpan(
                f"input {name!r}: span ({start}, {end}) does not fit the value",
                section_path=where,
            )


def _split_segments(text: str, scope: Scope, path: str) -> tuple[Segment, ...]:
    """Split ``text`` at each ``{{placeholder}}`` into literal + value segments.

    Substitution is **scoped to the declared signature**: a token whose name is
    in scope is a hole; any other ``{{…}}`` token is literal content and passes
    through untouched. Each substituted span keeps its source param and taint,
    so redaction can target just the value.
    """
    segs: list[Segment] = []
    pos = 0
    for m in PLACEHOLDER_RE.finditer(text):
        if m.start() > pos:
            segs.append(Segment(text[pos : m.start()]))
        name = m.group(1)
        if name not in scope:
            segs.append(Segment(m.group(0)))  # undeclared → literal token, not a hole
            pos = m.end()
            continue
        v = scope[name]
        if not isinstance(v, tuple):  # _Binary/_Seq/_BinarySeq — not substitutable text
            raise PlaceholderTypeError(
                f"placeholder {{{{{name}}}}} is embedded in text but bound to "
                f"{_kind_of(v)}; only scalars can be substituted into text",
                section_path=path,
            )
        segs.extend(v)  # splice the value's segments — per-span taint + source param survive
        pos = m.end()
    if pos < len(text):
        segs.append(Segment(text[pos:]))
    return tuple(segs)


def _resolve_bind_value(expr: InputValue, scope: Scope, path: str) -> ScopeValue:
    """Resolve a bind expression to a scope value, taint carried in the spans.

    A whole-placeholder forwards the value intact (its segments keep their
    taint); an embedded placeholder splices, so a bind mixing sensitive +
    non-sensitive values stays fine-grained downstream — each span keeps its
    own taint and source param.
    """
    if isinstance(expr, str):
        whole = whole_placeholder(expr)
        if whole is not None:
            if whole not in scope:
                raise PlaceholderUnbound(
                    f"bind references unbound param {whole!r}", section_path=path
                )
            return scope[whole]  # forward intact — taint lives in the value
        return _split_segments(expr, scope, path)
    return _to_scope_value(expr, None, False)  # a literal Blob/Ref/scalar bind value


def _unwrap_sensitive(inputs: Mapping[str, object]) -> tuple[dict[str, InputValue], _Marks]:
    """Strip :class:`Sensitive` wrappers, returning bare inputs + their marks."""
    out: dict[str, InputValue] = {}
    marks: dict[str, _Spans | None] = {}
    for k, v in inputs.items():
        if isinstance(v, Sensitive):
            out[k] = v.value
            marks[k] = v.spans
        else:
            out[k] = v  # type: ignore[assignment]  # validated by _check_value
    return out, marks


class _Resolver:
    def __init__(self, observer: Observer | None) -> None:
        self.selections: dict[str, str | list[str]] = {}
        self.tags: set[str] = set()  # opaque labels of every reached section
        self.observer = observer

    def child_scope(
        self, unit: Unit, bind: Mapping[str, Value], scope: Scope, path: str
    ) -> Scope:
        out: dict[str, ScopeValue] = {}
        for p in unit.params:
            if p.name in bind:
                val = _resolve_bind_value(bind[p.name], scope, path)
            else:
                # coverage guarantees required params are bound; this is a default
                val = _to_scope_value(p.default, p.name, False)  # type: ignore[arg-type]
            if p.sensitive:  # child declares it sensitive → taint the whole bound value
                val = _mark_sensitive(val)
            out[p.name] = val
        return out

    def resolve_part(self, part: object, scope: Scope, path: str) -> RNode:
        if isinstance(part, Text):
            if part.raw:
                return RText(part.text, True, (Segment(part.text),))
            return RText(part.text, False, _split_segments(part.text, scope, path))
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
            if isinstance(v, _Binary):
                if isinstance(v.value, Blob):
                    return RInput(part.param, RBlob(v.value, sensitive=v.sensitive))
                return RInput(part.param, RRef(v.value, sensitive=v.sensitive))
            if isinstance(v, _BinarySeq):  # one hole → N ordered binary parts
                return RInputSeq(
                    part.param,
                    tuple(
                        RBlob(x, sensitive=v.sensitive)
                        if isinstance(x, Blob)
                        else RRef(x, sensitive=v.sensitive)
                        for x in v.values
                    ),
                )
            if isinstance(v, _Seq):
                raise InvalidInputType(
                    f"Input {part.param!r} is a key list; scalar, binary, or a list "
                    f"of binaries fills an Input",
                    section_path=path,
                )
            return RInput(part.param, RText("", True, v))  # text value: splice its segments
        raise TypeError(f"unknown content part: {type(part).__name__}")  # pragma: no cover

    def resolve_section(self, section: Section, scope: Scope, path: str) -> list[RNode]:
        self.tags.update(section.tags)  # collect tags of sections actually reached
        if isinstance(section, Static):
            return [self.resolve_part(p, scope, path) for p in section.parts]
        if isinstance(section, Child):
            cscope = self.child_scope(section.unit, section.bind, scope, path)
            return [self.resolve_unit(section.unit, cscope, path)]
        if isinstance(section, Arrange):
            return self._resolve_arrange(section, scope, path)
        # Select
        on = section.on
        if on not in scope:
            raise PlaceholderUnbound(f"Select selects on unbound param {on!r}", section_path=path)
        value = scope[on]
        if not isinstance(value, tuple):  # _Binary/_Seq/_BinarySeq — not a scalar key
            raise UnselectableInput(
                f"Select {section.name!r} selects on {_kind_of(value)}; "
                f"only scalars can be branch keys",
                section_path=path,
            )
        key = "".join(s.text for s in value)  # join segments → branch key (taint irrelevant)
        if key in section.cases:
            chosen = key
        elif section.default is not None:
            chosen = section.default
        else:
            shown = Text(key, segments=value).get_safe()
            raise NoCaseMatched(
                f"Select {section.name!r} got {shown!r}, no matching case and no default",
                section_path=path,
            )
        self.selections[path] = chosen
        if self.observer is not None:
            self.observer.on_event(BranchSelected(section_path=path, on=on, case_key=chosen))
        return self.resolve_section(section.cases[chosen], scope, f"{path} > {chosen}")

    def _resolve_arrange(self, section: Arrange, scope: Scope, path: str) -> list[RNode]:
        on = section.on
        if on not in scope:
            raise PlaceholderUnbound(f"Arrange selects on unbound param {on!r}", section_path=path)
        arr = scope[on]
        if not isinstance(arr, _Seq):
            raise InvalidInputType(
                f"Arrange {section.name!r} needs a list for {on!r}", section_path=path
            )
        nodes: list[RNode] = []
        for key in arr.keys:
            if key not in section.items:
                suffix, fields = name_hint(key, section.items)
                shown = Text(key, segments=(Segment(key, arr.sensitive),)).get_safe()
                raise UnknownArrangeKey(
                    f"Arrange {section.name!r}: {shown!r} is not an item "
                    f"{sorted(section.items)}{suffix}",
                    section_path=path,
                    fields=fields,
                )
            nodes.extend(self.resolve_section(section.items[key], scope, f"{path} > {key}"))
            if self.observer is not None:
                self.observer.on_event(BranchSelected(section_path=path, on=on, case_key=key))
        self.selections[path] = list(arr.keys)  # path → ordered keys (subset + order)
        return nodes

    def resolve_unit(self, unit: Unit, scope: Scope, path: str) -> RUnit:
        children: list[RNode] = []
        for section in unit.sections:
            children.extend(self.resolve_section(section, scope, f"{path} > {section.name}"))
        return RUnit(unit.name, unit.joiner, tuple(children))


def _validate_inputs(
    param_names: set[str],
    required: set[str],
    inputs: Mapping[str, InputValue],
    marks: _Marks,
    where: str,
) -> dict[str, Value]:
    """Validate inputs, collecting *all* problems (unknown / wrong-type / bad span / missing).

    A single problem is raised as its specific error; several are aggregated
    into one :class:`InputValidationError`, so a caller never has to re-run to
    discover the next mistake.
    """
    checked: dict[str, Value] = {}
    problems: list[PeisinoeError] = []
    for name, v in inputs.items():
        if name not in param_names:
            suffix, fields = name_hint(name, param_names)
            problems.append(
                UnknownInput(
                    f"input {name!r} is not a declared param of this template{suffix}",
                    section_path=where,
                    fields=fields,
                )
            )
            continue
        try:
            checked[name] = _check_value(name, v, where)
            _check_spans(name, checked[name], marks.get(name), where)
        except (InvalidInputType, InvalidSpan) as exc:
            problems.append(exc)
    for name in sorted(required - (set(inputs) & param_names)):
        problems.append(
            MissingInput(f"required param {name!r} was not provided", section_path=where)
        )
    if len(problems) == 1:
        raise problems[0]
    if problems:
        raise InputValidationError(problems, section_path=where)
    return checked


def resolve_unit(
    unit: Unit, inputs: Mapping[str, object], *, observer: Observer | None = None
) -> ResolvedPrompt:
    param_names = {p.name for p in unit.params}
    required = {p.name for p in unit.params if p.default is None}
    unwrapped, marks = _unwrap_sensitive(inputs)
    checked = _validate_inputs(param_names, required, unwrapped, marks, unit.name)
    scope: dict[str, ScopeValue] = {}
    for p in unit.params:
        raw = checked.get(p.name, p.default)
        scope[p.name] = _input_scope_value(
            raw, p.name, p.sensitive, marks  # type: ignore[arg-type]
        )

    if observer is not None:
        observer.on_event(ResolveBegan(name=unit.name, input_names=tuple(sorted(checked))))
    r = _Resolver(observer)
    root = r.resolve_unit(unit, scope, unit.name)
    rp = ResolvedPrompt(
        unit.name, ((None, root),), dict(r.selections), dict(checked), frozenset(r.tags)
    )
    _emit_resolved(observer, rp)
    return rp


def resolve_assembly(
    assembly: Assembly, inputs: Mapping[str, object], *, observer: Observer | None = None
) -> ResolvedPrompt:
    # Effective input names = those referenced by message binds; assembly-level
    # `params` may supply defaults/taint for them (binds swallow unit defaults).
    referenced: set[str] = set()
    for m in assembly.messages:
        for expr in m.bind.values():
            if isinstance(expr, str):
                referenced.update(extract_placeholders(expr))
    declared = {p.name: p for p in assembly.params}
    allowed = referenced | set(declared)
    required = {
        n for n in referenced if not (n in declared and declared[n].default is not None)
    }
    unwrapped, marks = _unwrap_sensitive(inputs)
    checked = _validate_inputs(allowed, required, unwrapped, marks, assembly.name)
    for name, param in declared.items():  # fill assembly-level defaults
        if param.default is not None and name in referenced and name not in checked:
            checked[name] = param.default

    if observer is not None:
        observer.on_event(ResolveBegan(name=assembly.name, input_names=tuple(sorted(checked))))
    r = _Resolver(observer)
    top: dict[str, ScopeValue] = {
        name: _input_scope_value(
            value, name, name in declared and declared[name].sensitive, marks
        )
        for name, value in checked.items()
    }
    messages: list[tuple[str | None, RUnit]] = []
    for i, m in enumerate(assembly.messages):
        path = f"[{i}:{m.role}] {m.unit.name}"
        cscope = r.child_scope(m.unit, m.bind, top, path)
        messages.append((m.role, r.resolve_unit(m.unit, cscope, path)))
    rp = ResolvedPrompt(
        assembly.name,
        tuple(messages),
        dict(r.selections),
        dict(checked),
        frozenset(r.tags),
        message_markers=tuple(m.markers for m in assembly.messages),
    )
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
    """A resolved prompt: messages of resolved nodes, plus identity.

    Treat it as immutable — the identity hashes are cached on first access,
    so nothing here is meant to be reassigned after construction.

    ``materialize()`` (loading + rendering) lives in
    :mod:`peisinoe_core.materialize`; ``to_dict``/``from_dict`` in
    :mod:`peisinoe_core.serialize`.
    """

    def __init__(
        self,
        name: str,
        messages: tuple[tuple[str | None, RUnit], ...],
        selections: dict[str, str | list[str]],
        inputs: dict[str, Value],
        tags: frozenset[str] = frozenset(),
        *,
        message_markers: tuple[Mapping[str, str | int | bool], ...] | None = None,
    ) -> None:
        self.name = name
        self.messages = messages
        self.selections = selections
        self.inputs = inputs
        self.tags = tags  # opaque labels reachable in this resolution (never hashed)
        # per-message opaque markers (never hashed); ride through to materialize.
        # Defaults are frozen so unit-path and assembly-path messages are equally
        # immutable (MessageSpec markers are already MappingProxyType).
        self.message_markers: tuple[Mapping[str, str | int | bool], ...] = (
            message_markers
            if message_markers is not None
            else tuple(_EMPTY_MARKERS for _ in messages)
        )

    @cached_property
    def structure_hash(self) -> str:
        payload = [[role, root.struct()] for role, root in self.messages]
        return node_hash("structure", canonical_encode(payload))

    @cached_property
    def instance_hash(self) -> str:
        """This exact filled prompt. Covers the real values, sensitive ones too.

        For a value that is easy to guess (a short PIN, an email), anyone who
        holds the hash can check a guess against it.
        """
        payload = [[role, root.inst()] for role, root in self.messages]
        return node_hash("instance", canonical_encode(payload))

    @property
    def meta(self) -> dict[str, object]:
        """Names, selections and hashes, never values.

        It holds :attr:`instance_hash`, so treat it like that hash.
        """
        out: dict[str, object] = {
            "name": self.name,
            "selections": dict(self.selections),
            "input_names": sorted(self.inputs),
            "tags": sorted(self.tags),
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
        """The compiled artifact, as plain dicts (see :mod:`peisinoe_core.serialize`).

        Contains the real input values — including ``sensitive(...)`` ones —
        so treat the result with the same confidentiality as the values in it.
        """
        from .serialize import resolved_to_dict

        return resolved_to_dict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ResolvedPrompt:
        from .serialize import resolved_from_dict

        return resolved_from_dict(data)

    def __repr__(self) -> str:
        return f"ResolvedPrompt(name={self.name!r}, messages={len(self.messages)})"
