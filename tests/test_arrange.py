"""Arrange — ordered multi-select (unifies "select multiple of N" + ordering).

An input list of keys picks items in that order; subset = which keys, order =
their order. Both are structural, so they move the hashes.
"""

from __future__ import annotations

import json

import pytest

import peisinoe_core as p


def _unit(*keys: str) -> p.Unit:
    items = {k: p.Static(k, f"[{k.upper()}]") for k in keys}
    return p.Unit("U", params=("layout",), sections=(p.Arrange("body", on="layout", items=items),))


def test_arrange_subset_and_order() -> None:
    unit = _unit("a", "b", "c")
    assert unit.resolve({"layout": ["a", "b", "c"]}).materialize_text() == "[A]\n\n[B]\n\n[C]"
    assert unit.resolve({"layout": ["c", "a"]}).materialize_text() == "[C]\n\n[A]"  # subset + order
    assert unit.resolve({"layout": []}).materialize_text() == ""  # empty = nothing


def test_arrange_order_is_structural() -> None:
    unit = _unit("a", "b")
    ab = unit.resolve({"layout": ["a", "b"]})
    ba = unit.resolve({"layout": ["b", "a"]})
    assert ab.structure_hash != ba.structure_hash  # different positions → different hash
    assert ab.instance_hash != ba.instance_hash


def test_arrange_subset_is_structural() -> None:
    unit = _unit("a", "b")
    one = unit.resolve({"layout": ["a"]})
    two = unit.resolve({"layout": ["a", "b"]})
    assert one.structure_hash != two.structure_hash


def test_arrange_records_ordered_keys() -> None:
    unit = _unit("a", "b")
    assert unit.resolve({"layout": ["b", "a"]}).selections == {"U > body": ["b", "a"]}


def test_arrange_unknown_key_raises() -> None:
    unit = _unit("a")
    with pytest.raises(p.errors.UnknownArrangeKey):
        unit.resolve({"layout": ["nope"]})


def test_arrange_non_list_input_raises() -> None:
    unit = _unit("a")
    with pytest.raises(p.errors.InvalidInputType):
        unit.resolve({"layout": "a"})  # scalar where a list is required


def test_arrange_nests_other_sections() -> None:
    inner = p.Select(
        "v", on="mode", cases={"x": p.Static("x", "X"), "y": p.Static("y", "Y")}, default="x"
    )
    unit = p.Unit(
        "U",
        params=("layout", "mode"),
        sections=(
            p.Arrange("body", on="layout", items={"a": p.Static("a", "[A]"), "sel": inner}),
        ),
    )
    assert unit.resolve({"layout": ["sel", "a"], "mode": "y"}).materialize_text() == "Y\n\n[A]"


def test_arrange_full_version_tracks_item_content() -> None:
    def u(text: str) -> p.Unit:
        return p.Unit(
            "U", params=("l",), sections=(p.Arrange("b", on="l", items={"x": p.Static("x", text)}),)
        )

    assert u("X").full_version() != u("Y").full_version()  # item content is in the template hash


def test_arrange_round_trips() -> None:
    unit = _unit("a", "b")
    u2 = p.Unit.from_dict(json.loads(json.dumps(unit.to_dict())))
    assert u2.sha == unit.sha  # template round-trips

    r = unit.resolve({"layout": ["b", "a"]})
    r2 = p.ResolvedPrompt.from_dict(json.loads(json.dumps(r.to_dict())))
    assert r2.instance_hash == r.instance_hash  # resolved round-trips (order preserved)
    assert r2.materialize_text() == "[B]\n\n[A]"
    assert r2.selections == {"U > body": ["b", "a"]}
