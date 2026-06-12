"""Phase 5 — serialization round-trips (the compiled-artifact guarantee)."""

from __future__ import annotations

import hashlib
import json

import pytest

from peisinoe_core.content import Blob, Input, Ref, Text
from peisinoe_core.errors import SerializationError, UnknownKind
from peisinoe_core.resolve import ResolvedPrompt
from peisinoe_core.sections import Child, Param, Select, Static
from peisinoe_core.unit import Assembly, MessageSpec, Unit


def _roundtrip(d: dict) -> dict:
    """Force the data through real JSON to catch any non-JSON values."""
    return json.loads(json.dumps(d))


def _rich_unit() -> Unit:
    child = Unit("child", params=("a",), sections=(Static("cs", Text("a={{a}}")),))
    rules = Select(
        "rules",
        on="tier",
        cases={
            "free": Static("free", "F"),
            "pro": Static("pro", Text("P {{limit}}"), Blob("image/png", b"\x89PNG")),
        },
        default="free",
    )
    return Unit(
        "u",
        params=("tier", "img", Param("limit", default="10")),
        sections=(
            Static("head", Text("Hi {{limit}}")),
            rules,
            Static("pic", Input("img")),
            Child("c", child, bind={"a": "{{limit}}"}),
        ),
        joiner="\n",
    )


def test_unit_roundtrip_preserves_hash() -> None:
    u = _rich_unit()
    restored = Unit.from_dict(_roundtrip(u.to_dict()))
    assert restored.sha == u.sha
    assert restored.full_version() == u.full_version()


def test_assembly_roundtrip_preserves_hash() -> None:
    sys_u = Unit("Sys", params=("name",), sections=(Static("h", Text("Hi {{name}}")),))
    asm = Assembly("chat", messages=(MessageSpec("system", sys_u, bind={"name": "{{name}}"}),))
    restored = Assembly.from_dict(_roundtrip(asm.to_dict()))
    assert restored.sha == asm.sha


def test_resolved_roundtrip_preserves_hashes_and_text() -> None:
    u = _rich_unit()
    r = u.resolve({"tier": "pro", "img": Blob("image/png", b"abc")})
    restored = ResolvedPrompt.from_dict(_roundtrip(r.to_dict()))
    assert restored.structure_hash == r.structure_hash
    assert restored.instance_hash == r.instance_hash
    assert restored.selections == r.selections


def test_resolved_is_a_compiled_artifact() -> None:
    # A text-only resolved prompt materializes from its dict alone — no
    # access to the original Unit objects.
    u = Unit("u", params=("name",), sections=(Static("s", Text("Hi {{name}}")),))
    data = _roundtrip(u.resolve({"name": "Ada"}).to_dict())
    restored = ResolvedPrompt.from_dict(data)
    assert restored.materialize_text() == "Hi Ada"


def test_blob_survives_as_base64() -> None:
    raw = bytes(range(256))
    u = Unit("u", params=("img",), sections=(Static("p", Input("img")),))
    r = u.resolve({"img": Blob("application/octet-stream", raw)})
    restored = ResolvedPrompt.from_dict(_roundtrip(r.to_dict()))
    msg = restored.materialize(policy="eager")[0]
    blob = msg.parts[0]
    assert isinstance(blob, Blob)
    assert blob.data == raw
    assert blob.fingerprint == hashlib.sha256(raw).hexdigest()


def test_ref_fingerprint_roundtrips() -> None:
    u = Unit("u", params=("img",), sections=(Static("p", Input("img")),))
    ref = Ref("image/png", "s3://b/x.png", fingerprint="a" * 64)
    r = u.resolve({"img": ref})
    restored = ResolvedPrompt.from_dict(_roundtrip(r.to_dict()))
    assert restored.instance_hash == r.instance_hash


def test_unknown_kind_rejected() -> None:
    with pytest.raises(UnknownKind):
        Unit.from_dict({"schema": 1, "kind": "unit", "name": "u", "joiner": "",
                        "params": [], "sections": [{"kind": "bogus", "name": "x"}]})


def test_schema_mismatch_rejected() -> None:
    u = Unit("u", sections=(Static("s", "x"),))
    data = u.to_dict()
    data["schema"] = 2
    with pytest.raises(SerializationError):
        Unit.from_dict(data)
