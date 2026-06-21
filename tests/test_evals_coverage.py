"""Coverage and staleness — variant-space measures over a plan, pure (no model)."""

from __future__ import annotations

import peisinoe_core as p
from peisinoe_tools.evals import (
    EvalPlan,
    EvalSpec,
    Target,
    coverage,
    plan,
    stale,
)

SPEC = EvalSpec(metric="safe", target=Target(all_of=("safety",)), scorer="s:v1")


def tiered_unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Static("intro", "Hi.", tags=("smoke",)),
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


def three_tier_unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief"),
                    "pro": p.Static("pp", "detailed", tags=("safety",)),
                    "enterprise": p.Static("e", "audited"),
                },
                default="free",
            ),
        ),
    )


def _hash_for(pl: EvalPlan, case: str) -> str:
    return next(c.structure_hash for c in pl.reachable if c.selections["U > rules"] == case)


# --- coverage ---------------------------------------------------------------


def test_coverage_config_and_branch() -> None:
    pl = plan(tiered_unit(), [SPEC])  # targets pro only
    report = coverage(pl)
    assert (report.config_total, report.config_covered) == (2, 1)
    assert report.configs_uncovered == (_hash_for(pl, "free"),)
    assert (report.branch_total, report.branch_covered) == (2, 1)
    assert report.branches_uncovered == ("U > rules=free",)
    assert report.config_ratio == 0.5
    assert report.excluded == 0


def test_coverage_exclude_narrows_denominator() -> None:
    pl = plan(tiered_unit(), [SPEC])
    report = coverage(pl, exclude=lambda c: c.selections.get("U > rules") == "free")
    assert report.excluded == 1
    assert (report.config_total, report.config_covered) == (1, 1)
    assert report.config_ratio == 1.0
    assert report.branches_uncovered == ()


def test_coverage_arrange_is_item_level_not_ordering() -> None:
    arr = p.Unit(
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
    # Two orderings of the same items — branch denominator stays item-level (a, b).
    pl = plan(arr, [EvalSpec("m", Target(all_of=("a-tag",)), "s:v1")],
              domains={"layout": [("a", "b"), ("b", "a")]})
    report = coverage(pl)
    covered_labels = set(_branches_of(pl))
    assert covered_labels == {"U > body:a", "U > body:b"}
    assert report.branch_total == 2  # items, not the 2 orderings


def _branches_of(pl: EvalPlan) -> set[str]:
    from peisinoe_tools.evals.coverage import _branches

    return _branches(pl.reachable)


# --- stale ------------------------------------------------------------------


def test_stale_identical_plans() -> None:
    report = stale(plan(tiered_unit(), [SPEC]), plan(tiered_unit(), [SPEC]))
    assert report.plan_changed is False
    assert report.added == () and report.removed == () and report.retargeted == ()
    assert len(report.unchanged) == 2


def test_stale_added_and_removed_variants() -> None:
    prior = plan(three_tier_unit(), [SPEC], domains={"tier": ["free", "pro", "enterprise"]})
    current = plan(three_tier_unit(), [SPEC], domains={"tier": ["free", "pro"]})
    report = stale(prior, current)
    assert report.plan_changed is True
    assert report.removed == (_hash_for(prior, "enterprise"),)
    assert report.added == ()
    assert set(report.unchanged) == {_hash_for(current, "free"), _hash_for(current, "pro")}


def test_stale_retargeted_when_specs_change() -> None:
    smoke = EvalSpec("fmt", Target(all_of=("smoke",)), "s:v1")  # targets all configs
    prior = plan(tiered_unit(), [SPEC])
    current = plan(tiered_unit(), [SPEC, smoke])
    report = stale(prior, current)
    assert report.plan_changed is True
    assert report.added == () and report.removed == ()
    assert set(report.retargeted) == {_hash_for(current, "free"), _hash_for(current, "pro")}
