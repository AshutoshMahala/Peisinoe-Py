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


# --- granularity: direct text is fine-grained; binds are conservative --------


def test_direct_text_is_fine_grained() -> None:
    # Each placeholder is its own segment: only the sensitive value is masked.
    unit = p.Unit(
        "U",
        params=(p.Param("secret", sensitive=True), "public"),
        sections=(p.Static("s", p.Text("{{secret}}-{{public}}")),),
    )
    part = _only_part(unit.resolve({"secret": "xyz", "public": "ok"}))
    assert part.get_raw() == "xyz-ok"
    assert part.get_safe() == "[REDACTED]-ok"


def test_bind_mixing_sensitivities_is_fine_grained() -> None:
    # Taint travels in the segments, so a bind mixing a sensitive + non-sensitive
    # span stays fine-grained in the child — only the secret is masked.
    child = p.Unit("C", params=("v",), sections=(p.Static("s", p.Text("v={{v}}")),))
    parent = p.Unit(
        "P",
        params=(p.Param("secret", sensitive=True), "public"),
        sections=(p.Child("c", child, bind={"v": "{{secret}}-{{public}}"}),),
    )
    part = _only_part(parent.resolve({"secret": "xyz", "public": "ok"}))
    assert part.get_raw() == "v=xyz-ok"
    assert part.get_safe() == "v=[REDACTED]-ok"  # only the secret span


def test_taint_survives_grandchild_forwarding() -> None:
    # secret → v (child) → w (grandchild), mixed with a non-sensitive span the
    # whole way down — granularity holds across two bind hops.
    grand = p.Unit("G", params=("w",), sections=(p.Static("s", p.Text("w={{w}}")),))
    child = p.Unit(
        "C",
        params=("v",),
        sections=(p.Child("g", grand, bind={"w": "{{v}}!"}),),
    )
    parent = p.Unit(
        "P",
        params=(p.Param("secret", sensitive=True), "public"),
        sections=(p.Child("c", child, bind={"v": "{{secret}}-{{public}}"}),),
    )
    part = _only_part(parent.resolve({"secret": "xyz", "public": "ok"}))
    assert part.get_raw() == "w=xyz-ok!"
    assert part.get_safe() == "w=[REDACTED]-ok!"


def test_child_declared_sensitive_taints_literal_bind() -> None:
    # The child param is declared sensitive; a literal bind value gets masked.
    child = p.Unit(
        "C", params=(p.Param("v", sensitive=True),), sections=(p.Static("s", p.Text("v={{v}}")),)
    )
    parent = p.Unit("P", sections=(p.Child("c", child, bind={"v": "literal"}),))
    part = _only_part(parent.resolve({}))
    assert part.get_raw() == "v=literal"
    assert part.get_safe() == "v=[REDACTED]"


def test_redactor_sees_source_param_across_mixed_bind() -> None:
    # Spliced spans keep their SOURCE param (secret / public), not the relay
    # name v — a custom redactor keys on what the data is.
    child = p.Unit("C", params=("v",), sections=(p.Static("s", p.Text("v={{v}}")),))
    parent = p.Unit(
        "P",
        params=(p.Param("secret", sensitive=True), "public"),
        sections=(p.Child("c", child, bind={"v": "{{secret}}-{{public}}"}),),
    )
    part = _only_part(parent.resolve({"secret": "xyz", "public": "ok"}))

    def mask(ctx: p.RedactionContext) -> str:
        return f"<{ctx.param}>"

    assert part.get_safe(mask) == "v=<secret>-ok"


def test_mixed_bind_hashes_are_input_only() -> None:
    # Marking a bound source param sensitive must not move any hash.
    def build(secret_sensitive: bool) -> p.Unit:
        child = p.Unit("C", params=("v",), sections=(p.Static("s", p.Text("v={{v}}")),))
        return p.Unit(
            "P",
            params=(p.Param("secret", sensitive=secret_sensitive), "public"),
            sections=(p.Child("c", child, bind={"v": "{{secret}}-{{public}}"}),),
        )

    marked = build(True).resolve({"secret": "xyz", "public": "ok"})
    plain = build(False).resolve({"secret": "xyz", "public": "ok"})
    assert marked.structure_hash == plain.structure_hash
    assert marked.instance_hash == plain.instance_hash


# --- binary inputs -----------------------------------------------------------


def test_sensitive_blob_input_redacts_to_marker() -> None:
    unit = p.Unit(
        "U", params=(p.Param("img", sensitive=True),), sections=(p.Static("s", p.Input("img")),)
    )
    part = unit.resolve({"img": p.Blob("image/png", b"\x89PNG\r\n")}).materialize()[0].parts[0]
    assert isinstance(part, p.Blob)
    assert part.sensitive is True
    assert part.get_safe() == "[REDACTED]"
    assert part.get_raw() == "<image/png>"  # a descriptor — never the bytes


def test_nonsensitive_blob_input_shows_descriptor() -> None:
    unit = p.Unit("U", params=("img",), sections=(p.Static("s", p.Input("img")),))
    part = unit.resolve({"img": p.Blob("image/png", b"x")}).materialize()[0].parts[0]
    assert part.sensitive is False
    assert part.get_safe() == "<image/png>"


def test_sensitive_ref_input_redacts_lazily() -> None:
    unit = p.Unit(
        "U", params=(p.Param("img", sensitive=True),), sections=(p.Static("s", p.Input("img")),)
    )
    ref = p.Ref("image/png", "s3://b/x.png", fingerprint="a" * 64)
    part = unit.resolve({"img": ref}).materialize(policy="lazy")[0].parts[0]
    assert isinstance(part, p.Deferred)
    assert part.sensitive is True
    assert part.get_safe() == "[REDACTED]"


# --- safe repr (no accidental leaks via print/log) ---------------------------


def test_repr_does_not_leak_sensitive_text() -> None:
    unit = p.Unit(
        "U",
        params=(p.Param("email", sensitive=True),),
        sections=(p.Static("s", p.Text("E {{email}}")),),
    )
    part = unit.resolve({"email": "ada@x.com"}).materialize()[0].parts[0]
    assert "ada@x.com" not in repr(part)
    assert "[REDACTED]" in repr(part)


def test_repr_blob_never_dumps_bytes() -> None:
    b = p.Blob("image/png", b"\x89PNG\r\n secret-bytes")
    assert "secret-bytes" not in repr(b)
    assert "image/png" in repr(b)
