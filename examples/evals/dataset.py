"""Datasets — cross rows over the variant space, then aggregate.

The mock answers *per input* (SimulatedModel(respond=...)), so some rows pass and
some fail — exactly what a real run looks like, but deterministic.

    python examples/evals/dataset.py
"""

from __future__ import annotations

from collections.abc import Sequence

import peisinoe_core as p
from peisinoe_tools.evals import (
    Equals,
    EvalSpec,
    ModelOutput,
    SimulatedModel,
    Target,
    aggregate,
    from_records,
    plan,
    run_dataset,
)


def main() -> None:
    faq = p.Unit("faq", params=("q",), sections=(
        p.Static("ask", "Answer the question: {{q}}", tags=("faq",)),
    ))
    spec = EvalSpec("exact", Target(all_of=("faq",)), Equals())   # output must equal `expected`
    pl = plan(faq, [spec], domains={"q": ["hours"]})

    rows = from_records([
        {"q": "hours",  "expected": "We're open 9 to 5."},
        {"q": "refund", "expected": "Refunds within 30 days."},
    ])

    # mock: knows the hours, doesn't know refunds → one PASS, one FAIL
    def respond(messages: Sequence[p.Message]) -> ModelOutput:
        text = " ".join(part.text for m in messages for part in m.parts if isinstance(part, p.Text))
        answer = "We're open 9 to 5." if "hours" in text else "Sorry, I don't know."
        return ModelOutput.from_text(answer)

    dr = run_dataset(faq, pl, rows, SimulatedModel(respond))
    for result in dr.results:
        print(f"  row {result.row_id}: {result.score.verdict.value}  ->  {result.output.text!r}")

    for agg in aggregate(dr.results):
        print(f"metric {agg.key}: {agg.pass_rate:.0%} pass ({agg.counts})")


if __name__ == "__main__":
    main()
