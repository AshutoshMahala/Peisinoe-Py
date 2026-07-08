"""Markers (opaque, unhashed, transported) + Assembly-level default params.

Markers: key->scalar metadata on Unit/MessageSpec/Assembly — NEVER hashed, never
interpreted, carried through resolve/materialize to ``Message.markers`` so BYO
adapters can read them. Assembly params: binds swallow unit defaults, so the
assembly may re-supply defaults/taint; defaults ARE hashed (omit-when-empty keeps
pre-params assemblies' hashes unchanged — locked by golden vectors).
"""

from __future__ import annotations

import pytest

import peisinoe_core as p


def _unit() -> p.Unit:
    return p.Unit(
        "u",
        params=(p.Param("mode", default="fast"),),
        sections=(p.Static("s", p.Text("mode={{mode}}")),),
    )


def test_markers_never_change_identity() -> None:
    plain = _unit()
    marked = p.Unit(
        "u",
        params=(p.Param("mode", default="fast"),),
        sections=(p.Static("s", p.Text("mode={{mode}}")),),
        markers={"description": "demo", "priority": 3, "beta": True},
    )
    assert plain.sha == marked.sha  # unit markers unhashed
    asm_plain = p.Assembly("a", (p.MessageSpec("system", plain, {"mode": "{{mode}}"}),))
    asm_marked = p.Assembly(
        "a",
        (p.MessageSpec("system", marked, {"mode": "{{mode}}"}, markers={"cache": "breakpoint"}),),
        markers={"owner": "team-x"},
    )
    assert asm_plain.sha == asm_marked.sha  # slot + assembly markers unhashed


def test_slot_markers_ride_to_materialized_message() -> None:
    asm = p.Assembly(
        "a",
        (
            p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}, markers={"cache": "breakpoint"}),
            p.MessageSpec("user", _unit(), {"mode": "slow"}),
        ),
    )
    msgs = asm.resolve({"mode": "fast"}).materialize()
    assert dict(msgs[0].markers) == {"cache": "breakpoint"}
    assert dict(msgs[1].markers) == {}  # unmarked slots get an empty mapping


def test_unit_resolve_messages_have_empty_markers() -> None:
    [msg] = _unit().resolve({}).materialize()
    assert dict(msg.markers) == {}


def test_assembly_default_fills_swallowed_unit_default() -> None:
    # The unit has a default for `mode`, but the bind re-exposes it as required...
    asm = p.Assembly("a", (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),))
    with pytest.raises(p.errors.PeisinoeError):
        asm.resolve({})
    # ...assembly params restore it.
    asm2 = p.Assembly(
        "a",
        (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),),
        params=(p.Param("mode", default="fast"),),
    )
    assert asm2.resolve({}).materialize_text() == "mode=fast"
    assert asm2.resolve({"mode": "slow"}).materialize_text() == "mode=slow"  # input wins


def test_assembly_params_are_hashed_but_empty_is_legacy_shape() -> None:
    base = p.Assembly("a", (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),))
    with_default = p.Assembly(
        "a",
        (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),),
        params=(p.Param("mode", default="fast"),),
    )
    other_default = p.Assembly(
        "a",
        (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),),
        params=(p.Param("mode", default="slow"),),
    )
    assert base.sha != with_default.sha  # a default changes outputs → hashed
    assert with_default.sha != other_default.sha
    empty_params = p.Assembly(
        "a", (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}),), params=()
    )
    assert empty_params.sha == base.sha  # omit-when-empty: legacy hashes stable


def test_assembly_sensitive_param_taints() -> None:
    unit = p.Unit("u", params=("email",), sections=(p.Static("s", p.Text("to {{email}}")),))
    asm = p.Assembly(
        "a",
        (p.MessageSpec("user", unit, {"email": "{{email}}"}),),
        params=(p.Param("email", sensitive=True),),
    )
    [msg] = asm.resolve({"email": "a@b.com"}).materialize()
    part = msg.parts[0]
    assert isinstance(part, p.Text)
    assert part.get_safe() == "to [REDACTED]"
    assert part.get_raw() == "to a@b.com"


def test_markers_round_trip_serialization() -> None:
    asm = p.Assembly(
        "a",
        (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}, markers={"cache": "breakpoint"}),),
        params=(p.Param("mode", default="fast"),),
        markers={"owner": "team-x"},
    )
    from peisinoe_core.serialize import assembly_from_dict, assembly_to_dict

    back = assembly_from_dict(assembly_to_dict(asm))
    assert back.sha == asm.sha
    assert dict(back.markers) == {"owner": "team-x"}
    assert dict(back.messages[0].markers) == {"cache": "breakpoint"}
    assert back.params[0].default == "fast"
    assert back.resolve({}).materialize_text() == "mode=fast"


def test_bad_marker_values_rejected_with_coded_error() -> None:
    with pytest.raises(p.errors.InvalidMarker) as exc:
        p.Unit("u", markers={"x": [1, 2]})  # type: ignore[dict-item]
    assert exc.value.diagnostic is not None
    assert str(exc.value.diagnostic.code).startswith("peisinoe:E.Build.Marker.")


def test_resolved_serialization_round_trips_markers() -> None:
    # The compiled artifact must carry slot markers — an adapter materializing
    # from a serialized ResolvedPrompt gets the same Message.markers.
    from peisinoe_core.resolve import ResolvedPrompt
    from peisinoe_core.serialize import resolved_to_dict

    asm = p.Assembly(
        "a",
        (p.MessageSpec("system", _unit(), {"mode": "{{mode}}"}, markers={"cache": "breakpoint"}),),
    )
    r = asm.resolve({"mode": "fast"})
    back = ResolvedPrompt.from_dict(resolved_to_dict(r))
    assert back.structure_hash == r.structure_hash
    assert back.instance_hash == r.instance_hash
    [msg] = back.materialize()
    assert dict(msg.markers) == {"cache": "breakpoint"}
    # markerless prompts keep the legacy artifact shape (key omitted)
    plain = _unit().resolve({})
    assert "message_markers" not in resolved_to_dict(plain)
    [plain_msg] = ResolvedPrompt.from_dict(resolved_to_dict(plain)).materialize()
    assert dict(plain_msg.markers) == {}


def test_message_markers_are_immutable_on_both_paths() -> None:
    [unit_msg] = _unit().resolve({}).materialize()
    asm = p.Assembly("a", (p.MessageSpec("system", _unit(), {"mode": "x"}, markers={"k": 1}),))
    [asm_msg] = asm.resolve({}).materialize()
    for msg in (unit_msg, asm_msg):
        with pytest.raises(TypeError):
            msg.markers["boom"] = "no"  # type: ignore[index]
