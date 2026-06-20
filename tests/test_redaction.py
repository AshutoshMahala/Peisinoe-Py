"""Redaction: marking (Param.sensitive / sensitive()), taint propagation,
targeted value-level masking, and that none of it touches identity."""

from __future__ import annotations

import json

import peisinoe_core as p


def _only_part(r: p.ResolvedPrompt) -> p.Text:
    parts = r.materialize()[0].parts
    assert len(parts) == 1
    part = parts[0]
    assert isinstance(part, p.Text)
    return part


# --- targeting: only the value is masked, literals survive -------------------


def test_value_level_targeting() -> None:
    unit = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("Email: {{email}}.")),),
    )
    part = _only_part(unit.resolve({"email": "ada@example.com"}))
    assert part.get_raw() == "Email: ada@example.com."
    assert part.get_safe() == "Email: [REDACTED]."


def test_nothing_marked_is_passed_through() -> None:
    unit = p.Unit("U", params=("name",), sections=(p.Static("s", p.Text("Hi {{name}}")),))
    part = _only_part(unit.resolve({"name": "Ada"}))
    assert part.get_raw() == "Hi Ada"
    assert part.get_safe() == "Hi Ada"


# --- the two front doors -----------------------------------------------------


def test_call_time_sensitive_wrapper() -> None:
    unit = p.Unit("U", params=("note",), sections=(p.Static("s", p.Text("Note: {{note}}.")),))
    # wrapped → masked
    part = _only_part(unit.resolve({"note": p.sensitive("SSN 123")}))
    assert part.get_raw() == "Note: SSN 123."
    assert part.get_safe() == "Note: [REDACTED]."
    # same param, bare value → not masked
    assert _only_part(unit.resolve({"note": "hello"})).get_safe() == "Note: hello."


# --- taint follows the data across binds -------------------------------------


def test_taint_propagates_through_child_bind() -> None:
    child = p.Unit("C", params=("v",), sections=(p.Static("s", p.Text("v={{v}}")),))
    parent = p.Unit(
        "P",
        params=(p.Param("secret", sensitive=True),),
        sections=(p.Child("c", child, bind={"v": "{{secret}}"}),),
    )
    part = _only_part(parent.resolve({"secret": "xyz"}))
    assert part.get_raw() == "v=xyz"
    assert part.get_safe() == "v=[REDACTED]"


def test_taint_propagates_through_assembly_message_bind() -> None:
    inner = p.Unit(
        "Inner", params=("contact",), sections=(p.Static("s", p.Text("Reach {{contact}}.")),)
    )
    asm = p.Assembly("A", messages=(p.MessageSpec("system", inner, bind={"contact": "{{email}}"}),))
    part = _only_part(asm.resolve({"email": p.sensitive("ada@x.com")}))
    assert part.get_raw() == "Reach ada@x.com."
    assert part.get_safe() == "Reach [REDACTED]."


# --- redactor strategies -----------------------------------------------------


def test_opaque_id_is_stable_and_context_aware() -> None:
    unit = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("E {{email}}")),),
    )
    part = _only_part(unit.resolve({"email": "ada@x.com"}))
    tok = part.get_safe(p.opaque_id)
    assert tok.startswith("E <redacted:") and tok.endswith(">")
    assert part.get_safe(p.opaque_id) == tok  # deterministic

    def mask(ctx: p.RedactionContext) -> str:
        return f"[{ctx.param}={str(ctx.value)[0]}***]"

    assert part.get_safe(mask) == "E [email=a***]"


# --- identity is untouched ---------------------------------------------------


def test_sensitive_is_not_in_any_hash() -> None:
    marked = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("E {{email}}")),),
    )
    plain = p.Unit("U", params=("email",), sections=(p.Static("s", p.Text("E {{email}}")),))
    assert marked.sha == plain.sha
    rm, rp = marked.resolve({"email": "a"}), plain.resolve({"email": "a"})
    assert rm.structure_hash == rp.structure_hash
    assert rm.instance_hash == rp.instance_hash


def test_materialize_text_is_raw() -> None:
    unit = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("E {{email}}")),),
    )
    # what the model gets is always the real value
    assert unit.resolve({"email": "secret"}).materialize_text() == "E secret"


# --- serialization round-trips marking + segments ----------------------------


def test_roundtrip_preserves_sensitivity() -> None:
    unit = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("E {{email}}")),),
    )
    # template round-trip preserves Param.sensitive
    u2 = p.Unit.from_dict(json.loads(json.dumps(unit.to_dict())))
    assert u2.params[0].sensitive is True

    # resolved round-trip preserves segment taint → still redacts
    r = unit.resolve({"email": "ada@x.com"})
    r2 = p.ResolvedPrompt.from_dict(json.loads(json.dumps(r.to_dict())))
    assert r2.instance_hash == r.instance_hash
    assert _only_part(r2).get_safe() == "E [REDACTED]"
