"""Scenario / expressiveness matrix — the engine's real control-flow contract.

These exercise the engine the way IRL prompt systems do (A/B, feature flags,
enumeration, attribution, versioning) rather than unit-by-unit. They lock the
*supported* patterns and pin the *boundary* — the limit-tests (multi-select,
ordering) assert current behavior on purpose, so they fail loudly when we add
support for the missing ones.
"""

from __future__ import annotations

import itertools

import pytest

import peisinoe_core as p


def _flag(name: str, text: str) -> p.Select:
    """A boolean feature flag as an on/off Select (off renders nothing)."""
    return p.Select(
        name,
        on=name,
        cases={"on": p.Static(f"s_{name}", text), "off": p.Static(f"n_{name}", "")},
        default="off",
    )


# --- 1. if / else ------------------------------------------------------------


def test_if_else_via_two_case_select() -> None:
    unit = p.Unit(
        "U",
        params=("flag",),
        sections=(
            p.Select(
                "branch",
                on="flag",
                cases={"on": p.Static("y", "YES"), "off": p.Static("n", "NO")},
                default="off",
            ),
        ),
    )
    assert unit.resolve({"flag": "on"}).materialize_text() == "YES"
    assert unit.resolve({"flag": "off"}).materialize_text() == "NO"
    assert unit.resolve({"flag": "anything"}).materialize_text() == "NO"  # default = else


def test_selection_is_equality_not_range() -> None:
    # The engine matches str(value) against case keys — there is no ordering,
    # so a "higher" value does not pick a "greater" branch; it hits default.
    unit = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select(
                "t",
                on="tier",
                cases={"gold": p.Static("g", "GOLD"), "silver": p.Static("s", "SILVER")},
                default="silver",
            ),
        ),
    )
    assert unit.resolve({"tier": "gold"}).materialize_text() == "GOLD"
    assert unit.resolve({"tier": "platinum"}).materialize_text() == "SILVER"  # no range logic


def test_bool_condition_is_rejected() -> None:
    # Feature flags are naturally booleans, but bool inputs are rejected
    # (bool/1 must never alias in a hash) — encode as "on"/"off" or 0/1.
    unit = p.Unit("U", params=("flag",), sections=(_flag("flag", "X"),))
    with pytest.raises(p.errors.InvalidInputType):
        unit.resolve({"flag": True})


# --- 2. nested if / else -----------------------------------------------------


def test_nested_if_else() -> None:
    inner = p.Select(
        "inner",
        on="b",
        cases={"on": p.Static("bon", "B-ON"), "off": p.Static("boff", "B-OFF")},
        default="off",
    )
    unit = p.Unit(
        "U",
        params=("a", "b"),
        sections=(
            p.Select(
                "outer",
                on="a",
                cases={"on": inner, "off": p.Static("aoff", "A-OFF")},
                default="off",
            ),
        ),
    )
    assert unit.resolve({"a": "on", "b": "on"}).materialize_text() == "B-ON"
    assert unit.resolve({"a": "on", "b": "off"}).materialize_text() == "B-OFF"
    assert unit.resolve({"a": "off", "b": "on"}).materialize_text() == "A-OFF"  # inner skipped


# --- 3. select one of N ------------------------------------------------------


def test_select_one_of_n() -> None:
    choices = ("alpha", "beta", "gamma", "delta")
    unit = p.Unit(
        "U",
        params=("choice",),
        sections=(
            p.Select(
                "pick",
                on="choice",
                cases={k: p.Static(k, k.upper()) for k in choices},
                default="alpha",
            ),
        ),
    )
    for k in choices:
        assert unit.resolve({"choice": k}).materialize_text() == k.upper()


# --- 4. select MULTIPLE of N (no native primitive → N independent flags) ------


def test_select_multiple_via_independent_flags() -> None:
    items = ("a", "b", "c")
    unit = p.Unit("U", params=items, sections=tuple(_flag(k, f"[{k.upper()}]") for k in items))
    assert unit.resolve({"a": "on", "b": "off", "c": "on"}).materialize_text() == "[A]\n\n[C]"
    assert unit.resolve({"a": "off", "b": "off", "c": "off"}).materialize_text() == ""
    # the subset space is the full power set
    assert len(list(unit.enumerate_selections())) == 2 ** len(items)


def test_single_select_cannot_pick_a_subset() -> None:
    # LIMIT: one Select picks exactly one case — never a subset. (Update if a
    # native multi-select primitive is added.)
    unit = p.Unit(
        "U",
        params=("c",),
        sections=(
            p.Select(
                "pick",
                on="c",
                cases={"a": p.Static("a", "[A]"), "b": p.Static("b", "[B]")},
                default="a",
            ),
        ),
    )
    outputs = {unit.resolve({"c": v}).materialize_text() for v in ("a", "b", "x")}
    assert outputs == {"[A]", "[B]"}  # only single-choice outputs, never "[A]\n\n[B]"


# --- 5. nested single-select + nested multi-select ---------------------------


def test_nested_single_and_multi() -> None:
    # multi-select (N flags) lives inside a sub-unit, nested under one case of a
    # single-select.
    features = p.Unit(
        "Features", params=("x", "y"), sections=(_flag("x", "[X]"), _flag("y", "[Y]"))
    )
    unit = p.Unit(
        "U",
        params=("tier", "x", "y"),
        sections=(
            p.Select(
                "tier",
                on="tier",
                cases={
                    "free": p.Static("f", "FREE"),
                    "pro": p.Child("feat", features, bind={"x": "{{x}}", "y": "{{y}}"}),
                },
                default="free",
            ),
        ),
    )
    assert unit.resolve({"tier": "free", "x": "on", "y": "on"}).materialize_text() == "FREE"
    assert unit.resolve({"tier": "pro", "x": "on", "y": "off"}).materialize_text() == "[X]"
    assert unit.resolve({"tier": "pro", "x": "on", "y": "on"}).materialize_text() == "[X]\n\n[Y]"


# --- 6. select in an ORDER (NOT supported) -----------------------------------


def test_no_dynamic_ordering() -> None:
    # LIMIT: sections are a fixed tuple; no input reorders them. Declaration
    # order is the only order. (Update if dynamic ordering is added.)
    items = ("a", "b", "c")
    unit = p.Unit("U", params=items, sections=tuple(_flag(k, f"[{k.upper()}]") for k in items))
    outputs = {
        unit.resolve(dict(zip(items, combo, strict=True))).materialize_text()
        for combo in itertools.product(["on", "off"], repeat=len(items))
    }
    for out in outputs:
        if "[A]" in out and "[C]" in out:
            assert out.index("[A]") < out.index("[C]")  # A always before C
    assert "[C]\n\n[A]" not in outputs  # no input can reverse the order


# --- 7. enumerate over choices ----------------------------------------------


def test_enumerate_independent_flags_is_power_set() -> None:
    items = ("a", "b", "c")
    unit = p.Unit("U", params=items, sections=tuple(_flag(k, "x") for k in items))
    assert len(list(unit.enumerate_selections())) == 2 ** len(items)


def test_enumerate_overgenerates_for_correlated_selects() -> None:
    # LIMIT: enumerate is the Cartesian over Selects, not over reachable inputs.
    # One param driving two Selects (A/B over two places) counts 2x2=4, but only
    # (a,a) and (b,b) are reachable. (Update if reachable enumeration is added.)
    unit = p.Unit(
        "U",
        params=("variant",),
        sections=(
            p.Select(
                "rules",
                on="variant",
                cases={"a": p.Static("ra", "RA"), "b": p.Static("rb", "RB")},
                default="a",
            ),
            p.Select(
                "closing",
                on="variant",
                cases={"a": p.Static("ca", "CA"), "b": p.Static("cb", "CB")},
                default="a",
            ),
        ),
    )
    assert len(list(unit.enumerate_selections())) == 4  # structural Cartesian
    reachable = {unit.resolve({"variant": v}).structure_hash for v in ("a", "b")}
    assert len(reachable) == 2  # only two configs an input can actually produce


# --- versioning / attribution properties ------------------------------------


def test_selective_eval_invalidation() -> None:
    # Editing one branch invalidates only that variant's attribution key.
    def build(pro_text: str) -> p.Unit:
        return p.Unit(
            "U",
            params=("tier",),
            sections=(
                p.Select(
                    "rules",
                    on="tier",
                    cases={"free": p.Static("f", "brief"), "pro": p.Static("p", pro_text)},
                    default="free",
                ),
            ),
        )

    v1, v2 = build("detailed"), build("detailed + examples")
    free1, free2 = v1.resolve({"tier": "free"}), v2.resolve({"tier": "free"})
    pro1, pro2 = v1.resolve({"tier": "pro"}), v2.resolve({"tier": "pro"})
    assert free1.structure_hash == free2.structure_hash  # unaffected variant stable
    assert pro1.structure_hash != pro2.structure_hash  # edited variant invalidated
    assert v1.full_version() != v2.full_version()  # the template changed


def test_attribution_key_ignores_nonselecting_inputs() -> None:
    unit = p.Unit(
        "U",
        params=("tier", "user"),
        sections=(
            p.Static("g", "Hi {{user}}."),
            p.Select(
                "r",
                on="tier",
                cases={"free": p.Static("f", "brief"), "pro": p.Static("p", "detail")},
                default="free",
            ),
        ),
    )
    a = unit.resolve({"tier": "pro", "user": "Ada"})
    b = unit.resolve({"tier": "pro", "user": "Bob"})
    assert a.structure_hash == b.structure_hash  # stable across non-selecting values
    assert a.instance_hash != b.instance_hash  # cache key still tracks the value


def test_reachable_configs_have_distinct_structure_hashes() -> None:
    # A/B over multiple places: every reachable config is collision-free.
    unit = p.Unit(
        "U",
        params=("variant", "verbose"),
        sections=(
            p.Select(
                "rules",
                on="variant",
                cases={"a": p.Static("ra", "RA"), "b": p.Static("rb", "RB")},
                default="a",
            ),
            _flag("verbose", "DEBUG"),
        ),
    )
    hashes = {
        (variant, verbose): unit.resolve({"variant": variant, "verbose": verbose}).structure_hash
        for variant, verbose in itertools.product(["a", "b"], ["on", "off"])
    }
    assert len(set(hashes.values())) == 4  # all four reachable configs distinct
