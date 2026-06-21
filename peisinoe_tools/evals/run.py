"""The runner — execute a plan's tasks against a model and score the output.

For each task: resolve + materialize the config to core ``Message``s, call the
(bring-your-own) model, and score the output with the spec's scorer. The layer
**records and scores; it does not control** — a model or scorer that raises
becomes an ``ERROR`` verdict, not a crash. Tier 2a is synchronous and in-memory:
no rows, repetition, caching, or persistence (those are 2b).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from peisinoe_core import Assembly, Unit, materialize

from .plan import EvalPlan, EvalTask
from .runtime import Model, ModelOutput
from .scoring import Score, ScoreContext, Scorer, Verdict

Template = Unit | Assembly


@dataclass(frozen=True)
class RunResult:
    """One scored execution — keyed by variant + eval, with the observed output."""

    structure_hash: str
    eval_spec_hash: str
    metric: str
    score: Score
    output: ModelOutput


def run(template: Template, plan: EvalPlan, model: Model) -> list[RunResult]:
    """Run every task in ``plan`` against ``model`` and score it."""
    results: list[RunResult] = []
    for task in plan.tasks:
        metric = task.spec.metric
        try:
            resolved = template.resolve(task.config.inputs)
            if resolved.structure_hash != task.config.structure_hash:
                # the plan was built from a *different* template — refuse to misattribute
                raise ValueError(
                    f"structure_hash mismatch: plan expects {task.config.structure_hash}, "
                    f"this template resolves {resolved.structure_hash} (plan/template differ)"
                )
            output = model.generate(materialize(resolved))
        except Exception as exc:  # bad template, or a model that raised — record, don't crash
            score = Score(metric, Verdict.ERROR, detail={"error": repr(exc)})
            output = ModelOutput()
        else:
            score = _score(task, output)
        results.append(
            RunResult(task.config.structure_hash, task.eval_spec_hash, metric, score, output)
        )
    return results


def _score(task: EvalTask, output: ModelOutput) -> Score:
    scorer = task.spec.scorer
    if not isinstance(scorer, Scorer):
        return Score(task.spec.metric, Verdict.SKIP, detail={"reason": "scorer is a bare identity"})
    ctx = ScoreContext(output=output, inputs=task.config.inputs, config=task.config)
    try:
        score = scorer.score(ctx)
    except Exception as exc:  # a scorer that raises is an ERROR verdict, not a crash
        return Score(task.spec.metric, Verdict.ERROR, detail={"error": repr(exc)})
    # the spec's metric is authoritative — normalize so RunResult.metric == score.metric
    return replace(score, metric=task.spec.metric)
