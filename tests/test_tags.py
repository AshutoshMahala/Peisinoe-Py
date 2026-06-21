"""Generic block tags — opaque labels for targeting (eval coverage etc.).

Tags are never hashed; resolve collects the tags of *reached* sections;
enumerate_reachable surfaces them per config so a caller can target a subset.
"""

from __future__ import annotations

import json

import peisinoe_core as p


def test_tags_collected_only_from_reached_sections() -> None:
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Static("intro", "Hi.", tags=("smoke",)),
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief", tags=("free-only",)),
                    "pro": p.Static("pp", "detailed", tags=("safety",)),
                },
                default="free",
                tags=("rules",),
            ),
        ),
    )
    assert unit.resolve({"tier": "pro"}).tags == frozenset({"smoke", "rules", "safety"})
    assert unit.resolve({"tier": "free"}).tags == frozenset({"smoke", "rules", "free-only"})


def test_tags_are_never_hashed() -> None:
    tagged = p.Unit("U", params=("x",), sections=(p.Static("s", "{{x}}", tags=("safety",)),))
    plain = p.Unit("U", params=("x",), sections=(p.Static("s", "{{x}}"),))
    assert tagged.full_version() == plain.full_version()
    rt, rp = tagged.resolve({"x": "1"}), plain.resolve({"x": "1"})
    assert rt.structure_hash == rp.structure_hash
    assert rt.instance_hash == rp.instance_hash


def test_child_tags_and_child_block_tag_collected() -> None:
    child = p.Unit("C", sections=(p.Static("s", "x", tags=("child-content",)),))
    parent = p.Unit("P", sections=(p.Child("c", child, tags=("child-block",)),))
    assert parent.resolve({}).tags == frozenset({"child-content", "child-block"})


def test_enumerate_reachable_carries_tags_for_targeting() -> None:
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief"),
                    "pro": p.Static("pp", "detailed", tags=("safety",)),
                },
                default="free",
            ),
        ),
    )
    configs = unit.enumerate_reachable()
    safety = [c for c in configs if "safety" in c.tags]
    assert len(safety) == 1
    assert safety[0].selections == {"U > rules": "pro"}


def test_arrange_item_tags_collected_when_included() -> None:
    unit = p.Unit(
        "U",
        params=("layout",),
        sections=(
            p.Arrange(
                "body",
                on="layout",
                items={
                    "a": p.Static("a", "[A]", tags=("a-tag",)),
                    "b": p.Static("b", "[B]", tags=("b-tag",)),
                },
            ),
        ),
    )
    assert unit.resolve({"layout": ["a"]}).tags == frozenset({"a-tag"})  # b not included
    assert unit.resolve({"layout": ["a", "b"]}).tags == frozenset({"a-tag", "b-tag"})


def test_tags_round_trip() -> None:
    unit = p.Unit(
        "U",
        params=("x",),
        sections=(
            p.Static("s", "{{x}}", tags=("a", "b")),
            p.Select("sel", on="x", cases={"1": p.Static("o", "O", tags=("c",))},
                     default="1", tags=("d",)),
        ),
    )
    u2 = p.Unit.from_dict(json.loads(json.dumps(unit.to_dict())))
    assert u2.sha == unit.sha
    assert u2.sections[0].tags == ("a", "b")

    r = unit.resolve({"x": "1"})
    r2 = p.ResolvedPrompt.from_dict(json.loads(json.dumps(r.to_dict())))
    assert r2.tags == r.tags
