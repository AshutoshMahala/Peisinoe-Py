"""Serialization — ``to_dict`` / ``from_dict`` for templates and resolved
prompts.

Plain dicts (stdlib ``json`` round-trips them); :class:`Blob` bytes are
base64. A serialized :class:`~peisinoe_core.resolve.ResolvedPrompt` is the
**compiled artifact**: a backend in any language can load it, verify its
hashes, and materialize it without implementing build or resolve.

The round-trip guarantee (a tested property): ``from_dict(to_dict(x))``
has identical hashes and equivalent structure.

**Confidentiality**: a serialized ``ResolvedPrompt`` contains the real input
values — including ones passed via ``sensitive(...)`` — in ``"inputs"`` and in
segment text (a backend must be able to materialize it). Sensitivity taint is
preserved per segment, but the artifact itself must be handled with the same
confidentiality as the values inside it; it is not a safe thing to log.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from types import MappingProxyType

from .content import Blob, Content, Input, Ref, Segment, Text, Value
from .errors import SerializationError, UnknownKind
from .resolve import RBlob, ResolvedPrompt, RInput, RInputSeq, RLeaf, RNode, RRef, RText, RUnit
from .sections import Arrange, Child, Param, Section, Select, Static
from .unit import Assembly, MessageSpec, Unit

SCHEMA = 1


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(s: object) -> bytes:
    if not isinstance(s, str):
        raise SerializationError(f"expected base64 string, got {type(s).__name__}")
    return base64.b64decode(s)


def _get(d: Mapping[str, object], key: str) -> object:
    if key not in d:
        raise SerializationError(f"missing key {key!r}")
    return d[key]


def _str(d: Mapping[str, object], key: str) -> str:
    v = _get(d, key)
    if not isinstance(v, str):
        raise SerializationError(f"{key!r} must be a string")
    return v


def _tags(d: Mapping[str, object]) -> tuple[str, ...]:
    t = d.get("tags", [])
    if not isinstance(t, list) or not all(isinstance(x, str) for x in t):
        raise SerializationError("tags must be a list of strings")
    return tuple(t)


# --- values (scalars / Blob / Ref) -----------------------------------------


def _value_to_dict(v: Value) -> dict[str, object]:
    if isinstance(v, bool):  # pragma: no cover - validated upstream
        raise SerializationError("bool is not a serializable value")
    if isinstance(v, str):
        return {"t": "s", "v": v}
    if isinstance(v, int):
        return {"t": "i", "v": v}
    if isinstance(v, Blob):
        return {"t": "blob", "media_type": v.media_type, "data": _b64(v.data)}
    if isinstance(v, Ref):
        return {"t": "ref", "media_type": v.media_type, "uri": v.uri, "fingerprint": v.fingerprint}
    if isinstance(v, tuple):
        if v and all(isinstance(x, (Blob, Ref)) for x in v):
            # An ordered binary sequence: a DISJOINT tag — "list" stays the
            # str-only Arrange encoding, never silently widened (auditable).
            return {"t": "binary_seq", "v": [_value_to_dict(x) for x in v]}
        return {"t": "list", "v": list(v)}
    raise SerializationError(f"not a serializable value: {type(v).__name__}")  # pragma: no cover


def _value_from_dict(d: object) -> Value:
    if not isinstance(d, Mapping):
        raise SerializationError("value must be an object")
    t = _get(d, "t")
    if t == "s":
        return _str(d, "v")
    if t == "i":
        v = _get(d, "v")
        if isinstance(v, bool) or not isinstance(v, int):
            raise SerializationError("int value must be an integer")
        return v
    if t == "blob":
        return Blob(_str(d, "media_type"), _unb64(_get(d, "data")))
    if t == "ref":
        fp = d.get("fingerprint")
        if fp is not None and not isinstance(fp, str):
            raise SerializationError("ref fingerprint must be a string or null")
        return Ref(_str(d, "media_type"), _str(d, "uri"), fingerprint=fp)
    if t == "list":
        items = _get(d, "v")
        if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
            raise SerializationError("list value items must be strings")
        return tuple(items)
    if t == "binary_seq":
        items = _get(d, "v")
        if not isinstance(items, list) or not items:
            raise SerializationError("binary_seq value must be a non-empty list")
        leaves = tuple(_value_from_dict(x) for x in items)
        if not all(isinstance(x, (Blob, Ref)) for x in leaves):
            raise SerializationError("binary_seq items must be blob/ref values")
        return leaves  # type: ignore[return-value]
    raise UnknownKind(
        f"unknown value tag {t!r} — this artifact may have been produced by a "
        f"newer Peisinoe; upgrade the reader or regenerate the artifact"
    )


# --- content parts ----------------------------------------------------------


def _content_to_dict(c: Content) -> dict[str, object]:
    if isinstance(c, Text):
        return {"kind": "text", "text": c.text, "raw": c.raw}
    if isinstance(c, Blob):
        return {"kind": "blob", "media_type": c.media_type, "data": _b64(c.data)}
    if isinstance(c, Ref):
        return {
            "kind": "ref",
            "media_type": c.media_type,
            "uri": c.uri,
            "fingerprint": c.fingerprint,
        }
    if isinstance(c, Input):
        return {"kind": "input", "param": c.param}
    raise SerializationError(f"unknown content: {type(c).__name__}")  # pragma: no cover


def _content_from_dict(d: object) -> Content:
    if not isinstance(d, Mapping):
        raise SerializationError("content must be an object")
    kind = _get(d, "kind")
    if kind == "text":
        raw = d.get("raw", False)
        return Text(_str(d, "text"), raw=bool(raw))
    if kind == "blob":
        return Blob(_str(d, "media_type"), _unb64(_get(d, "data")))
    if kind == "ref":
        fp = d.get("fingerprint")
        if fp is not None and not isinstance(fp, str):
            raise SerializationError("ref fingerprint must be a string or null")
        return Ref(_str(d, "media_type"), _str(d, "uri"), fingerprint=fp)
    if kind == "input":
        return Input(_str(d, "param"))
    raise UnknownKind(f"unknown content kind {kind!r}")


# --- sections ---------------------------------------------------------------


def _section_to_dict(s: Section) -> dict[str, object]:
    if isinstance(s, Static):
        return {
            "kind": "static",
            "name": s.name,
            "parts": [_content_to_dict(p) for p in s.parts],
            "tags": list(s.tags),
        }
    if isinstance(s, Select):
        return {
            "kind": "select",
            "name": s.name,
            "on": s.on,
            "default": s.default,
            "cases": {k: _section_to_dict(v) for k, v in s.cases.items()},
            "tags": list(s.tags),
        }
    if isinstance(s, Arrange):
        return {
            "kind": "arrange",
            "name": s.name,
            "on": s.on,
            "items": {k: _section_to_dict(v) for k, v in s.items.items()},
            "tags": list(s.tags),
        }
    if isinstance(s, Child):
        return {
            "kind": "child",
            "name": s.name,
            "unit": unit_to_dict(s.unit),
            "bind": {k: _value_to_dict(v) for k, v in s.bind.items()},
            "tags": list(s.tags),
        }
    raise SerializationError(f"unknown section: {type(s).__name__}")  # pragma: no cover


def _section_from_dict(d: object) -> Section:
    if not isinstance(d, Mapping):
        raise SerializationError("section must be an object")
    kind = _get(d, "kind")
    if kind == "static":
        parts = _get(d, "parts")
        if not isinstance(parts, list):
            raise SerializationError("static parts must be a list")
        return Static(_str(d, "name"), *[_content_from_dict(p) for p in parts], tags=_tags(d))
    if kind == "select":
        cases = _get(d, "cases")
        if not isinstance(cases, Mapping):
            raise SerializationError("select cases must be an object")
        default = d.get("default")
        if default is not None and not isinstance(default, str):
            raise SerializationError("select default must be a string or null")
        return Select(
            _str(d, "name"),
            on=_str(d, "on"),
            cases={k: _section_from_dict(v) for k, v in cases.items()},
            default=default,
            tags=_tags(d),
        )
    if kind == "arrange":
        items = _get(d, "items")
        if not isinstance(items, Mapping):
            raise SerializationError("arrange items must be an object")
        return Arrange(
            _str(d, "name"),
            on=_str(d, "on"),
            items={k: _section_from_dict(v) for k, v in items.items()},
            tags=_tags(d),
        )
    if kind == "child":
        bind = _get(d, "bind")
        if not isinstance(bind, Mapping):
            raise SerializationError("child bind must be an object")
        return Child(
            _str(d, "name"),
            unit_from_dict_inner(_get(d, "unit")),
            bind={k: _value_from_dict(v) for k, v in bind.items()},
            tags=_tags(d),
        )
    raise UnknownKind(f"unknown section kind {kind!r}")


# --- params -----------------------------------------------------------------


def _param_to_dict(p: Param) -> dict[str, object]:
    return {
        "name": p.name,
        "default": None if p.default is None else _value_to_dict(p.default),
        "sensitive": p.sensitive,
    }


def _param_from_dict(d: object) -> Param:
    if not isinstance(d, Mapping):
        raise SerializationError("param must be an object")
    default = d.get("default")
    parsed: object = None if default is None else _value_from_dict(default)
    if parsed is not None and not isinstance(parsed, (str, int)):
        raise SerializationError("param default must be a scalar or null")
    return Param(_str(d, "name"), default=parsed, sensitive=bool(d.get("sensitive", False)))


def _marker_map(raw: object, what: str) -> dict[str, str | int | bool]:
    if not isinstance(raw, Mapping):
        raise SerializationError(f"{what} must be an object")
    out: dict[str, str | int | bool] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str | int | bool):
            raise SerializationError(f"{what} must map str -> str|int|bool")
        out[key] = value
    return out


def _markers_from_dict(d: Mapping[str, object]) -> dict[str, str | int | bool]:
    return _marker_map(d.get("markers", {}), "markers")


# --- Unit / Assembly --------------------------------------------------------


def unit_to_dict(unit: Unit) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "kind": "unit",
        "name": unit.name,
        "joiner": unit.joiner,
        "params": [_param_to_dict(p) for p in unit.params],
        "sections": [_section_to_dict(s) for s in unit.sections],
        **({"markers": dict(unit.markers)} if unit.markers else {}),
    }


def unit_from_dict_inner(d: object) -> Unit:
    if not isinstance(d, Mapping):
        raise SerializationError("unit must be an object")
    if _get(d, "kind") != "unit":
        raise UnknownKind(f"expected a unit, got kind {d.get('kind')!r}")
    params = _get(d, "params")
    sections = _get(d, "sections")
    if not isinstance(params, list) or not isinstance(sections, list):
        raise SerializationError("unit params/sections must be lists")
    joiner = d.get("joiner", "\n\n")
    if not isinstance(joiner, str):
        raise SerializationError("joiner must be a string")
    return Unit(
        _str(d, "name"),
        params=[_param_from_dict(p) for p in params],
        sections=[_section_from_dict(s) for s in sections],
        joiner=joiner,
        markers=_markers_from_dict(d),
    )


def _check_schema(d: Mapping[str, object]) -> None:
    schema = d.get("schema")
    if schema != SCHEMA:
        raise SerializationError(
            f"unsupported schema {schema!r} (this build speaks schema {SCHEMA})"
        )


def unit_from_dict(d: Mapping[str, object]) -> Unit:
    _check_schema(d)
    return unit_from_dict_inner(d)


def assembly_to_dict(asm: Assembly) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "kind": "assembly",
        "name": asm.name,
        "messages": [
            {
                "role": m.role,
                "unit": unit_to_dict(m.unit),
                "bind": {k: _value_to_dict(v) for k, v in m.bind.items()},
                **({"markers": dict(m.markers)} if m.markers else {}),
            }
            for m in asm.messages
        ],
        **({"params": [_param_to_dict(p) for p in asm.params]} if asm.params else {}),
        **({"markers": dict(asm.markers)} if asm.markers else {}),
    }


def assembly_from_dict(d: Mapping[str, object]) -> Assembly:
    _check_schema(d)
    if _get(d, "kind") != "assembly":
        raise UnknownKind(f"expected an assembly, got kind {d.get('kind')!r}")
    raw = _get(d, "messages")
    if not isinstance(raw, list):
        raise SerializationError("assembly messages must be a list")
    messages = []
    for m in raw:
        if not isinstance(m, Mapping):
            raise SerializationError("message must be an object")
        bind = _get(m, "bind")
        if not isinstance(bind, Mapping):
            raise SerializationError("message bind must be an object")
        role = _get(m, "role")
        if role is not None and not isinstance(role, str):
            raise SerializationError("message role must be a string or null")
        messages.append(
            MessageSpec(
                role,
                unit_from_dict_inner(_get(m, "unit")),
                bind={k: _value_from_dict(v) for k, v in bind.items()},
                markers=_markers_from_dict(m),
            )
        )
    raw_params = d.get("params", [])
    if not isinstance(raw_params, list):
        raise SerializationError("assembly params must be a list")
    return Assembly(
        _str(d, "name"),
        messages,
        params=[_param_from_dict(p) for p in raw_params],
        markers=_markers_from_dict(d),
    )


# --- ResolvedPrompt (compiled artifact) ------------------------------------


def _segment_from_dict(s: object) -> Segment:
    if not isinstance(s, list) or len(s) != 3:
        raise SerializationError("segment must be [text, sensitive, param]")
    text, sens, param = s
    if not isinstance(text, str):
        raise SerializationError("segment text must be a string")
    if not isinstance(sens, bool):
        raise SerializationError("segment sensitive must be a bool")
    if param is not None and not isinstance(param, str):
        raise SerializationError("segment param must be a string or null")
    return Segment(text, sens, param)


def _rnode_to_dict(n: RNode) -> dict[str, object]:
    if isinstance(n, RText):
        return {
            "kind": "rtext",
            "literal": n.literal,
            "raw": n.raw,
            "segments": [[s.text, s.sensitive, s.param] for s in n.segments],
        }
    if isinstance(n, RBlob):
        return {
            "kind": "rblob",
            "media_type": n.blob.media_type,
            "data": _b64(n.blob.data),
            "sensitive": n.sensitive,
        }
    if isinstance(n, RRef):
        return {
            "kind": "rref",
            "media_type": n.ref.media_type,
            "uri": n.ref.uri,
            "fingerprint": n.ref.fingerprint,
            "sensitive": n.sensitive,
        }
    if isinstance(n, RInput):
        return {"kind": "rinput", "param": n.param, "node": _rnode_to_dict(n.node)}
    if isinstance(n, RInputSeq):
        return {
            "kind": "rinput_seq",
            "param": n.param,
            "nodes": [_rnode_to_dict(x) for x in n.nodes],
        }
    if isinstance(n, RUnit):
        return {
            "kind": "runit",
            "name": n.name,
            "joiner": n.joiner,
            "children": [_rnode_to_dict(c) for c in n.children],
        }
    raise SerializationError(f"unknown resolved node: {type(n).__name__}")  # pragma: no cover


def _rleaf_from_dict(d: object) -> RLeaf:
    node = _rnode_from_dict(d)
    if isinstance(node, (RText, RBlob, RRef)):
        return node
    raise SerializationError("rinput node must be a leaf")


def _rnode_from_dict(d: object) -> RNode:
    if not isinstance(d, Mapping):
        raise SerializationError("resolved node must be an object")
    kind = _get(d, "kind")
    if kind == "rtext":
        raw = bool(d.get("raw", False))
        if "segments" in d:
            raw_segs = _get(d, "segments")
            if not isinstance(raw_segs, list):
                raise SerializationError("rtext segments must be a list")
            segments = tuple(_segment_from_dict(s) for s in raw_segs)
        else:  # back-compat: a flat value is one literal segment
            segments = (Segment(_str(d, "value")),)
        return RText(_str(d, "literal"), raw, segments)
    if kind == "rblob":
        return RBlob(
            Blob(_str(d, "media_type"), _unb64(_get(d, "data"))),
            sensitive=bool(d.get("sensitive", False)),
        )
    if kind == "rref":
        fp = d.get("fingerprint")
        if fp is not None and not isinstance(fp, str):
            raise SerializationError("rref fingerprint must be a string or null")
        return RRef(
            Ref(_str(d, "media_type"), _str(d, "uri"), fingerprint=fp),
            sensitive=bool(d.get("sensitive", False)),
        )
    if kind == "rinput":
        return RInput(_str(d, "param"), _rleaf_from_dict(_get(d, "node")))
    if kind == "rinput_seq":
        raw_nodes = _get(d, "nodes")
        if not isinstance(raw_nodes, list) or not raw_nodes:
            raise SerializationError("rinput_seq nodes must be a non-empty list")
        seq_leaves = tuple(_rnode_from_dict(x) for x in raw_nodes)
        if not all(isinstance(x, (RBlob, RRef)) for x in seq_leaves):
            raise SerializationError("rinput_seq nodes must be binary leaves")
        return RInputSeq(_str(d, "param"), seq_leaves)  # type: ignore[arg-type]
    if kind == "runit":
        children = _get(d, "children")
        if not isinstance(children, list):
            raise SerializationError("runit children must be a list")
        return RUnit(
            _str(d, "name"),
            _str(d, "joiner"),
            tuple(_rnode_from_dict(c) for c in children),
        )
    raise UnknownKind(f"unknown resolved node kind {kind!r}")


def resolved_to_dict(rp: ResolvedPrompt) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "kind": "resolved",
        "name": rp.name,
        "selections": dict(rp.selections),
        "inputs": {k: _value_to_dict(v) for k, v in rp.inputs.items()},
        "tags": sorted(rp.tags),
        "messages": [[role, _rnode_to_dict(root)] for role, root in rp.messages],
        **(
            {"message_markers": [dict(m) for m in rp.message_markers]}
            if any(rp.message_markers)
            else {}
        ),
    }


def resolved_from_dict(d: Mapping[str, object]) -> ResolvedPrompt:
    _check_schema(d)
    if _get(d, "kind") != "resolved":
        raise UnknownKind(f"expected a resolved prompt, got kind {d.get('kind')!r}")
    raw_msgs = _get(d, "messages")
    if not isinstance(raw_msgs, list):
        raise SerializationError("messages must be a list")
    messages: list[tuple[str | None, RUnit]] = []
    for pair in raw_msgs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise SerializationError("each message must be a [role, node] pair")
        role, node = pair
        if role is not None and not isinstance(role, str):
            raise SerializationError("message role must be a string or null")
        root = _rnode_from_dict(node)
        if not isinstance(root, RUnit):
            raise SerializationError("message root must be a runit")
        messages.append((role, root))
    selections = _get(d, "selections")
    inputs = _get(d, "inputs")
    if not isinstance(selections, Mapping) or not isinstance(inputs, Mapping):
        raise SerializationError("selections/inputs must be objects")
    sel: dict[str, str | list[str]] = {}
    for k, v in selections.items():
        sel[str(k)] = [str(x) for x in v] if isinstance(v, list) else str(v)  # list = Arrange keys
    raw_markers = d.get("message_markers")
    message_markers: tuple[Mapping[str, str | int | bool], ...] | None = None
    if raw_markers is not None:
        if not isinstance(raw_markers, list) or len(raw_markers) != len(messages):
            raise SerializationError("message_markers must be a list matching messages")
        message_markers = tuple(
            MappingProxyType(_marker_map(m, "message_markers entry")) for m in raw_markers
        )
    return ResolvedPrompt(
        _str(d, "name"),
        tuple(messages),
        sel,
        {str(k): _value_from_dict(v) for k, v in inputs.items()},
        frozenset(_tags(d)),
        message_markers=message_markers,
    )
