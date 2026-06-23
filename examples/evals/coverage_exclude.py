"""Branch coverage, and excluding combinations that are reachable but invalid.

    python examples/evals/coverage_exclude.py
"""

from __future__ import annotations

import peisinoe_core as p
from peisinoe_tools.evals import (
    Contains,
    EvalSpec,
    Exclude,
    ModelOutput,
    SimulatedModel,
    Target,
    coverage,
    plan,
    run,
)


def main() -> None:
    # tier x region = 4 reachable variants.
    app = p.Unit("app", params=("tier", "region"), sections=(
        p.Select("plan", on="tier", cases={
            "free": p.Static("f", "Free plan.", tags=("plan",)),
            "pro":  p.Static("pp", "Pro plan.", tags=("plan",)),
        }, default="free"),
        p.Select("geo", on="region", cases={
            "us": p.Static("us", "US terms."),
            "eu": p.Static("eu", "EU terms."),
        }, default="us"),
    ))
    spec = EvalSpec("mentions_plan", Target(all_of=("plan",)), Contains("plan"))

    full = plan(app, [spec])
    print(f"reachable variants: {len(full.reachable)}")
    print(f"coverage (all 4): {coverage(full).config_covered}/{coverage(full).config_total}")

    # "free in the EU" is reachable by enumeration but not a real combination → exclude it.
    invalid = Exclude.combos([{"app > plan": "free", "app > geo": "eu"}])
    pruned = plan(app, [spec], exclude=invalid)
    print(f"after exclude: {len(pruned.reachable)} variants "
          f"(plan_fingerprint changed: {full.plan_fingerprint != pruned.plan_fingerprint})")

    # branch coverage tells you which Select cases were exercised
    run(app, pruned, SimulatedModel.fixed(ModelOutput.from_text("Here is your plan.")))
    cov = coverage(pruned)
    print(f"branch coverage: {cov.branch_covered}/{cov.branch_total}")


if __name__ == "__main__":
    main()
