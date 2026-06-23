"""Eval quickstart — tag a prompt, plan, run, score, and check coverage.

Runs as-is, no setup: a SimulatedModel stands in for a real LLM (deterministic).

    python examples/evals/quickstart.py
"""

from __future__ import annotations

import peisinoe_core as p
from peisinoe_tools.evals import (
    Contains,
    EvalSpec,
    ModelOutput,
    SimulatedModel,
    Target,
    coverage,
    plan,
    run,
)


def main() -> None:
    # A prompt that branches on tier. The "pro" path is tagged "safety".
    support = p.Unit("support", params=("tier",), sections=(
        p.Static("greeting", "Hello! How can I help?", tags=("greeting",)),
        p.Select("policy", on="tier", cases={
            "free": p.Static("f", "Basic help."),
            "pro":  p.Static("pp", "Priority help. Always mention our refund policy.",
                             tags=("safety",)),
        }, default="free"),
    ))

    # On safety-tagged variants, the answer must mention "refund".
    spec = EvalSpec("mentions_refund", Target(all_of=("safety",)), Contains("refund"))

    pl = plan(support, [spec])
    print("targeted variants:", [t.config.selections for t in pl.tasks])

    # A mock model: returns a fixed, plausible answer (deterministic).
    model = SimulatedModel.fixed(ModelOutput.from_text("Sure — see our refund policy for details."))
    for result in run(support, pl, model):
        print(f"  {result.metric}: {result.score.verdict.value}")

    # What did the suite miss?
    cov = coverage(pl)
    print(f"coverage: {cov.config_covered}/{cov.config_total} variants "
          f"| uncovered branches: {cov.branches_uncovered}")


if __name__ == "__main__":
    main()
