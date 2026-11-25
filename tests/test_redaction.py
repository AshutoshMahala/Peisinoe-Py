"""Redaction: marking (Param.sensitive / sensitive()), taint propagation,
targeted value-level masking, and that none of it touches identity."""

from __future__ import annotations

import json
import re

import pytest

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


# --- marking spans of a text value -------------------------------------------


def _note() -> p.Unit:
    return p.Unit("U", params=("note",), sections=(p.Static("s", p.Text("Note: {{note}}.")),))


def _spans(part: p.Text) -> list[tuple[str, bool]]:
    assert part.segments is not None
    return [(s.text, s.sensitive) for s in part.segments if s.param == "note"]


def test_span_masks_only_its_part_of_the_value() -> None:
    part = _only_part(_note().resolve({"note": p.sensitive("key sk-123 ok", spans=[(4, 10)])}))
    assert part.get_raw() == "Note: key sk-123 ok."
    assert part.get_safe() == "Note: key [REDACTED] ok."
    assert _spans(part) == [("key ", False), ("sk-123", True), (" ok", False)]
    # every piece of the value still names its source param
    assert part.segments is not None
    assert [s.param for s in part.segments] == [None, "note", "note", "note", None]


def test_detector_result_fits_as_it_is() -> None:
    text = "ada@x.com, then bob@y.org"
    found = [m.span() for m in re.finditer(r"\S+@\w+\.\w+", text)]
    part = _only_part(_note().resolve({"note": p.sensitive(text, spans=found)}))
    assert part.get_safe() == "Note: [REDACTED], then [REDACTED]."
    # nothing found marks nothing
    part = _only_part(_note().resolve({"note": p.sensitive("hello", spans=[])}))
    assert part.get_safe() == "Note: hello."


@pytest.mark.parametrize(
    ("spans", "expected"),
    [
        ([(4, 6), (0, 2)], [("ab", True), ("cd", False), ("ef", True)]),  # any order
        ([(0, 3), (2, 5)], [("abcde", True), ("f", False)]),  # overlap
        ([(0, 5), (1, 2)], [("abcde", True), ("f", False)]),  # one inside another
        ([(2, 4), (0, 2)], [("ab", True), ("cd", True), ("ef", False)]),  # touching
        ([(0, 3), (2, 4), (4, 5)], [("abcd", True), ("e", True), ("f", False)]),  # both
        ([(1, 2), (2, 2), (2, 3)], [("a", False), ("b", True), ("c", True), ("def", False)]),
        ([(1, 2), (1, 2)], [("a", False), ("b", True), ("cdef", False)]),  # twice
        ([(1, 4), (1, 2)], [("a", False), ("bcd", True), ("ef", False)]),  # same start
        ([(2, 2), (6, 6)], [("abcdef", False)]),  # empty
        ([(0, 1), (3, 3)], [("a", True), ("bcdef", False)]),  # empty beside a real one
        ([(0, 6)], [("abcdef", True)]),  # all of it
        ([[4, 6], (0, 2)], [("ab", True), ("cd", False), ("ef", True)]),  # pairs from JSON
    ],
)
def test_spans_become_runs(spans: list[tuple[int, int]], expected: list[tuple[str, bool]]) -> None:
    part = _only_part(_note().resolve({"note": p.sensitive("abcdef", spans=spans)}))
    assert _spans(part) == expected
    assert part.get_raw() == "Note: abcdef."


def test_spans_count_characters() -> None:
    part = _only_part(_note().resolve({"note": p.sensitive("é😀 sk", spans=[(3, 5)])}))
    assert part.get_safe() == "Note: é😀 [REDACTED]."


def test_spans_of_empty_text() -> None:
    marked = _note().resolve({"note": p.sensitive("", spans=[(0, 0)])})
    assert _only_part(marked).get_safe() == "Note: ."
    assert marked.to_dict() == _note().resolve({"note": ""}).to_dict()


def test_spans_are_not_in_any_hash() -> None:
    plain = _note().resolve({"note": "key cafe\u0301 ok"})
    # a span may even cut a character from its accent: the text is joined to hash
    marked = _note().resolve({"note": p.sensitive("key cafe\u0301 ok", spans=[(4, 8)])})
    assert marked.structure_hash == plain.structure_hash
    assert marked.instance_hash == plain.instance_hash
    assert marked.inputs == plain.inputs
    assert marked.materialize_text() == plain.materialize_text()


def test_spans_survive_binds_and_serialization() -> None:
    child = p.Unit("C", params=("v",), sections=(p.Static("s", p.Text("<{{v}}>"), p.Input("v")),))
    asm = p.Assembly("A", messages=(p.MessageSpec("user", child, bind={"v": "{{q}}!"}),))
    r = asm.resolve({"q": p.sensitive("key sk-123", spans=[(4, 10)])})
    back = p.ResolvedPrompt.from_dict(json.loads(json.dumps(r.to_dict())))
    for resolved in (r, back):
        assert _only_part(resolved).get_safe() == "<key [REDACTED]!>\n\nkey [REDACTED]!"
    assert back.instance_hash == r.instance_hash


def test_declared_sensitive_wins_over_spans() -> None:
    unit = p.Unit(
        "U", params=(p.Param("m", sensitive=True),), sections=(p.Static("s", p.Text("{{m}}")),)
    )
    part = _only_part(unit.resolve({"m": p.sensitive("ab", spans=[(0, 1)])}))
    assert part.get_safe() == "[REDACTED]"
    asm = p.Assembly(
        "A",
        messages=(p.MessageSpec("user", _note(), bind={"note": "{{m}}"}),),
        params=(p.Param("m", sensitive=True),),
    )
    part = _only_part(asm.resolve({"m": p.sensitive("ab", spans=[])}))
    assert part.get_safe() == "Note: [REDACTED]."


def test_branch_key_ignores_spans() -> None:
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(p.Select("s", on="tier", cases={"pro": p.Static("p", "Pro.")}),),
    )
    r = unit.resolve({"tier": p.sensitive("pro", spans=[(1, 2)])})
    assert r.materialize_text() == "Pro."


@pytest.mark.parametrize(
    "spans",
    [
        [(0, 4)],
        [(4, 4)],
        [(2, 1)],
        [(-1, 2)],
        [(0, 1), (0, 9)],
        [(0,)],
        [(0, 1, 2)],
        [5],
        ["ab"],
        [("0", "1")],
        [(0.0, 1.0)],
        [(False, True)],
        [(None, None)],
    ],
)
def test_bad_span(spans: list[tuple[int, int]]) -> None:
    with pytest.raises(p.errors.InvalidSpan) as ei:
        _note().resolve({"note": p.sensitive("abc", spans=spans)})
    assert str(ei.value.code) == "peisinoe:E.Resolve.Span.003"
    assert ei.value.section_path == "U"
    assert "'note'" in str(ei.value)


@pytest.mark.parametrize(
    "value",
    [42, ["a", "b"], p.Blob("image/png", b"x"), p.Ref("i/p", "u"), [p.Blob("image/png", b"x")]],
)
def test_only_text_has_spans(value: p.InputValue) -> None:
    with pytest.raises(p.errors.InvalidSpan, match="only be marked whole"):
        _note().resolve({"note": p.sensitive(value, spans=[(0, 1)])})


def test_bad_spans_are_collected_with_other_problems() -> None:
    unit = p.Unit("U", params=("a", "b", "c"), sections=(p.Static("s", "{{a}}{{b}}{{c}}"),))
    with pytest.raises(p.errors.InputValidationError) as ei:
        unit.resolve({
            "a": p.sensitive("x", spans=[(0, 2), (0, 3)]),  # one problem per input
            "zz": p.sensitive("x", spans=[(0, 2)]),  # unknown: its spans are not looked at
            "b": p.sensitive(1.5, spans=[(0, 2)]),  # type: ignore[arg-type]
        })
    assert [type(pr).__name__ for pr in ei.value.problems] == [
        "InvalidSpan", "UnknownInput", "InvalidInputType", "MissingInput",
    ]


# --- diagnostics never show a sensitive value --------------------------------


def _select() -> p.Unit:
    return p.Unit(
        "U", params=("k",), sections=(p.Select("s", on="k", cases={"a": p.Static("a", "A")}),)
    )


def test_unmatched_select_masks_a_sensitive_value() -> None:
    with pytest.raises(p.errors.NoCaseMatched, match="got 'hunter2'"):
        _select().resolve({"k": "hunter2"})
    with pytest.raises(p.errors.NoCaseMatched) as whole:
        _select().resolve({"k": p.sensitive("hunter2")})
    assert "got '[REDACTED]'" in str(whole.value) and "hunter2" not in str(whole.value)
    with pytest.raises(p.errors.NoCaseMatched) as part:
        _select().resolve({"k": p.sensitive("id hunter2", spans=[(3, 10)])})
    assert "got 'id [REDACTED]'" in str(part.value)
    # an empty bind has no segments at all
    parent = p.Unit("P", sections=(p.Child("c", _select(), bind={"k": ""}),))
    with pytest.raises(p.errors.NoCaseMatched, match="got ''"):
        parent.resolve({})


def test_unknown_arrange_key_masks_a_sensitive_key() -> None:
    def unit(declared: bool) -> p.Unit:
        return p.Unit(
            "U",
            params=(p.Param("k", sensitive=declared),),
            sections=(p.Arrange("s", on="k", items={"a": p.Static("a", "A")}),),
        )

    with pytest.raises(p.errors.UnknownArrangeKey, match="'hunter2' is not an item"):
        unit(False).resolve({"k": ["hunter2"]})
    parent = p.Unit("P", params=("k",), sections=(
        p.Child("c", unit(True), bind={"k": "{{k}}"}),))
    marked: list[tuple[p.Unit, p.InputValue | p.Sensitive]] = [
        (unit(False), p.sensitive(["hunter2"])),
        (unit(True), ["hunter2"]),
        (parent, ["hunter2"]),
    ]
    for template, value in marked:
        with pytest.raises(p.errors.UnknownArrangeKey) as ei:
            template.resolve({"k": value})
        assert "'[REDACTED]' is not an item" in str(ei.value)
        assert "hunter2" not in str(ei.value)
    # marking a key list changes nothing else
    assert unit(True).resolve({"k": ["a", "a"]}).materialize_text() == "A\n\nA"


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


def test_repr_of_the_resolved_tree_does_not_leak() -> None:
    note = p.sensitive("key sk-123 ok", spans=[(4, 10)])
    assert "sk-123" not in repr(note)
    r = _note().resolve({"note": note})
    tree = repr(r.messages)
    assert "sk-123" not in tree and "[REDACTED]" in tree
    assert "Segment('key ', sensitive=False, param='note')" in tree


def test_repr_blob_never_dumps_bytes() -> None:
    b = p.Blob("image/png", b"\x89PNG\r\n secret-bytes")
    assert "secret-bytes" not in repr(b)
    assert "image/png" in repr(b)
