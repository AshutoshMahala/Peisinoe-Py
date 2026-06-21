"""enumerate_reachable — the *reachable* config space (deduped by structure_hash).

Enumerates over input values, not Selects, so correlated Selects don't
over-generate; Arrange needs an explicit domain; nesting/defaults collapse.
"""

from __future__ import annotations

import pytest

import peisinoe_core as p


def _flag(name: str, text: str) -> p.Select:
    return p.Select(
        name,
        on=name,
        cases={"on": p.Static(f"s_{name}", text), "off": p.Static(f"n_{name}", "")},
        default="off",
    )


def test_correlated_selects_do_not_overgenerate() -> None:
    # variant drives two places: enumerate_selections = 4, reachable = 2.
    unit = p.Unit(
        "U",
        params=("variant",),
        sections=(
            p.Select("rules", on="variant",
                     cases={"a": p.Static("ra", "RA"), "b": p.Static("rb", "RB")}, default="a"),
            p.Select("closing", on="variant",
                     cases={"a": p.Static("ca", "CA"), "b": p.Static("cb", "CB")}, default="a"),
        ),
    )
    assert len(list(unit.enumerate_selections())) == 4  # structural
    configs = unit.enumerate_reachable()
    assert len(configs) == 2  # reachable
    assert {c.inputs["variant"] for c in configs} == {"a", "b"}


def test_auto_derives_independent_flag_matrix() -> None:
    unit = p.Unit("U", params=("a", "b"), sections=(_flag("a", "[A]"), _flag("b", "[B]")))
    configs = unit.enumerate_reachable()
    assert len(configs) == 4  # 2 flags → 2^2 reachable
    # every config's structure_hash is reproducible from its inputs
    for c in configs:
        assert unit.resolve(c.inputs).structure_hash == c.structure_hash


def test_nonselecting_inputs_do_not_multiply() -> None:
    # `user` is required but never affects structure → one config, not many.
    unit = p.Unit(
        "U",
        params=("tier", "user"),
        sections=(
            p.Static("g", "Hi {{user}}."),
            p.Select("r", on="tier",
                     cases={"free": p.Static("f", "F"), "pro": p.Static("p", "P")}, default="free"),
        ),
    )
    configs = unit.enumerate_reachable()
    assert len(configs) == 2  # only tier matters


def test_defaults_collapse() -> None:
    # default points at an existing case, so no value adds a new structure.
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select("r", on="tier",
                     cases={"free": p.Static("f", "F"), "pro": p.Static("p", "P")}, default="free"),
        ),
    )
    assert len(unit.enumerate_reachable()) == 2


def test_arrange_requires_a_domain() -> None:
    unit = p.Unit(
        "U",
        params=("layout",),
        sections=(p.Arrange("body", on="layout",
                            items={"a": p.Static("a", "[A]"), "b": p.Static("b", "[B]")}),),
    )
    with pytest.raises(ValueError, match="Arrange param 'layout'"):
        unit.enumerate_reachable()
    configs = unit.enumerate_reachable(domains={"layout": [["a", "b"], ["b", "a"], ["a"]]})
    assert len(configs) == 3  # each ordering/subset is its own structure


def test_assembly_reachable_through_message_binds() -> None:
    inner = p.Unit(
        "Inner",
        params=("tier",),
        sections=(
            p.Select("r", on="tier",
                     cases={"free": p.Static("f", "F"), "pro": p.Static("p", "P")}, default="free"),
        ),
    )
    asm = p.Assembly("A", messages=(p.MessageSpec("system", inner, bind={"tier": "{{tier}}"}),))
    configs = asm.enumerate_reachable()  # auto-derives `tier` through the bind
    assert len(configs) == 2
    assert {c.inputs["tier"] for c in configs} == {"free", "pro"}


def test_config_carries_runnable_inputs_and_selections() -> None:
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select("r", on="tier",
                     cases={"free": p.Static("f", "F"), "pro": p.Static("p", "P")}, default="free"),
        ),
    )
    configs = unit.enumerate_reachable()
    pro = next(c for c in configs if c.inputs["tier"] == "pro")
    assert pro.selections == {"U > r": "pro"}
    assert unit.resolve(pro.inputs).materialize_text() == "P"
