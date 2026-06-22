"""The runner — execute a plan (optionally over a dataset) against a model.

For each task — and each compatible dataset row — resolve + materialize the
config to core ``Message``s (after any ``prelude``), call the bring-your-own
model, and score the output. The layer **records and scores; it does not
control**: a model or scorer that raises becomes an ``ERROR`` verdict, not a
crash. Tier 2a/2b are synchronous and in-memory.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum

from peisinoe_core import Assembly, Message, ResolvedPrompt, Unit, Value, materialize
from peisinoe_core.errors import UnhashableContent

from .cache import Cache, cache_key
from .dataset import Row
from .plan import EvalPlan, EvalTask
from .runtime import Model, ModelOutput
from .scoring import Score, ScoreContext, Scorer, Verdict

Template = Unit | Assembly


class Cross(Enum):
    """How dataset rows compose with the variant space."""

    ALL = "all"  # comprehensive: partial rows fan out across all targeted variants
    PINNED = "pinned"  # targeted: each row resolves to the single variant it selects


@dataclass(frozen=True)
class RunResult:
    """One scored execution — keyed by variant + eval (+ row + repeat)."""

    structure_hash: str
    eval_spec_hash: str
    metric: str
    score: Score
    output: ModelOutput
    row_id: str | None = None
    repeat_index: int = 0


@dataclass(frozen=True)
class Unmatched:
    """A row that never ran, with why — so a bad dataset isn't a silent skip."""

    row_id: str
    reason: str  # "unresolved" (bad inputs / wrong template) | "no-targeted-variant"


@dataclass(frozen=True)
class DatasetRun:
    """The result of a dataset run — scored results plus rows that never ran."""

    results: tuple[RunResult, ...]
    unmatched: tuple[Unmatched, ...]


def run(
    template: Template,
    plan: EvalPlan,
    model: Model,
    *,
    repeats: int = 1,
    cache: Cache | None = None,
    cache_namespace: str | None = None,
) -> list[RunResult]:
    """Run every task in ``plan`` against ``model`` (no dataset), ``repeats`` times each."""
    _require_positive_repeats(repeats)
    _require_cache_namespace(cache, cache_namespace)
    results: list[RunResult] = []
    for task in plan.tasks:
        try:
            resolved = template.resolve(task.config.inputs)
            if resolved.structure_hash != task.config.structure_hash:
                raise ValueError(
                    f"structure_hash mismatch: plan expects {task.config.structure_hash}, "
                    f"this template resolves {resolved.structure_hash} (plan/template differ)"
                )
        except Exception as exc:  # bad template — record one ERROR, don't crash
            results.append(
                RunResult(
                    task.config.structure_hash,
                    task.eval_spec_hash,
                    task.spec.metric,
                    Score(task.spec.metric, Verdict.ERROR, detail={"error": repr(exc)}),
                    ModelOutput(),
                )
            )
            continue
        for repeat_index in range(repeats):
            results.append(
                _execute(
                    task, resolved, task.config.inputs, None, model, repeat_index,
                    cache=cache, cache_namespace=cache_namespace,
                )
            )
    return results


def run_dataset(
    template: Template,
    plan: EvalPlan,
    dataset: Sequence[Row],
    model: Model,
    *,
    cross: Cross = Cross.ALL,
    repeats: int = 1,
    cache: Cache | None = None,
    cache_namespace: str | None = None,
) -> DatasetRun:
    """Run a dataset against a plan, crossing or pinning rows to variants."""
    _require_positive_repeats(repeats)
    _require_unique_ids(dataset)
    _require_cache_namespace(cache, cache_namespace)
    results: list[RunResult] = []
    ran: set[str] = set()  # rows that produced ≥1 result
    resolved_ok: set[str] = set()  # rows whose inputs resolved at least once
    if cross is Cross.ALL:
        for task in plan.tasks:
            for row in dataset:
                combined: dict[str, Value] = {**task.config.inputs, **row.inputs}
                resolved = _try_resolve(template, combined)
                if resolved is None:
                    continue  # bad inputs — recorded as "unresolved" below
                resolved_ok.add(row.id)
                if resolved.structure_hash != task.config.structure_hash:
                    continue  # row pins a different variant — legitimate skip
                ran.add(row.id)
                for repeat_index in range(repeats):
                    results.append(
                        _execute(
                            task, resolved, combined, row, model, repeat_index,
                            cache=cache, cache_namespace=cache_namespace,
                        )
                    )
    else:  # PINNED
        by_structure = _tasks_by_structure(plan)
        for row in dataset:
            inputs = dict(row.inputs)
            resolved = _try_resolve(template, inputs)
            if resolved is None:
                continue
            resolved_ok.add(row.id)
            for task in by_structure.get(resolved.structure_hash, ()):
                ran.add(row.id)
                for repeat_index in range(repeats):
                    results.append(
                        _execute(
                            task, resolved, inputs, row, model, repeat_index,
                            cache=cache, cache_namespace=cache_namespace,
                        )
                    )
    return DatasetRun(tuple(results), _unmatched(dataset, ran, resolved_ok))


def _unmatched(
    dataset: Sequence[Row], ran: set[str], resolved_ok: set[str]
) -> tuple[Unmatched, ...]:
    out: list[Unmatched] = []
    seen: set[str] = set()
    for row in dataset:
        if row.id in ran or row.id in seen:
            continue
        seen.add(row.id)
        reason = "no-targeted-variant" if row.id in resolved_ok else "unresolved"
        out.append(Unmatched(row.id, reason))
    return tuple(out)


def _require_positive_repeats(repeats: int) -> None:
    if repeats < 1:
        raise ValueError(f"repeats must be >= 1, got {repeats}")


def _require_cache_namespace(cache: Cache | None, cache_namespace: str | None) -> None:
    # an instance_hash alone would reuse output across models — force a namespace
    if cache is not None and not cache_namespace:
        raise ValueError(
            "caching requires a non-empty cache_namespace to key by model/params "
            "(e.g. a model id, or run_fingerprint(meta))"
        )


def _require_unique_ids(dataset: Sequence[Row]) -> None:
    # result identity is (structure_hash, eval_spec_hash, row_id, repeat_index),
    # so duplicate ids would collide / hide rows — reject them up front
    seen: set[str] = set()
    dupes: set[str] = set()
    for row in dataset:
        if row.id in seen:
            dupes.add(row.id)
        seen.add(row.id)
    if dupes:
        raise ValueError(f"duplicate row id(s) in dataset: {sorted(dupes)}")


def _try_resolve(template: Template, inputs: Mapping[str, Value]) -> ResolvedPrompt | None:
    try:
        return template.resolve(inputs)
    except Exception:  # an incompatible row simply doesn't apply here
        return None


def _tasks_by_structure(plan: EvalPlan) -> dict[str, tuple[EvalTask, ...]]:
    out: dict[str, list[EvalTask]] = {}
    for task in plan.tasks:
        out.setdefault(task.config.structure_hash, []).append(task)
    return {k: tuple(v) for k, v in out.items()}


def _execute(
    task: EvalTask,
    resolved: ResolvedPrompt,
    inputs: Mapping[str, Value],
    row: Row | None,
    model: Model,
    repeat_index: int = 0,
    *,
    cache: Cache | None = None,
    cache_namespace: str | None = None,
) -> RunResult:
    metric = task.spec.metric
    prelude = row.prelude if row is not None else ()
    expected = row.expected if row is not None else None
    row_id = row.id if row is not None else None
    try:
        output = _generate(model, resolved, prelude, cache, cache_namespace)
    except Exception as exc:  # the harness misbehaved — record, don't crash
        score = Score(metric, Verdict.ERROR, detail={"error": repr(exc)})
        output = ModelOutput()
    else:
        score = _score(task, output, inputs=inputs, expected=expected)
    return RunResult(
        task.config.structure_hash, task.eval_spec_hash, metric, score, output, row_id, repeat_index
    )


def _generate(
    model: Model,
    resolved: ResolvedPrompt,
    prelude: Sequence[Message],
    cache: Cache | None,
    cache_namespace: str | None,
) -> ModelOutput:
    messages = (*prelude, *materialize(resolved))
    if cache is None or cache_namespace is None:
        return model.generate(messages)
    try:
        key = cache_key(resolved.instance_hash, prelude, cache_namespace)
    except UnhashableContent:
        return model.generate(messages)  # unhashable prelude ref — can't safely cache
    cached = cache.get(key)
    if cached is not None:
        return cached
    output = model.generate(messages)
    cache.set(key, output)
    return output


def _score(
    task: EvalTask,
    output: ModelOutput,
    *,
    inputs: Mapping[str, Value] | None = None,
    expected: object = None,
) -> Score:
    scorer = task.spec.scorer
    if not isinstance(scorer, Scorer):
        return Score(task.spec.metric, Verdict.SKIP, detail={"reason": "scorer is a bare identity"})
    ctx = ScoreContext(
        output=output,
        inputs=inputs if inputs is not None else task.config.inputs,
        expected=expected,
        config=task.config,
    )
    try:
        score = scorer.score(ctx)
    except Exception as exc:  # a scorer that raises is an ERROR verdict, not a crash
        return Score(task.spec.metric, Verdict.ERROR, detail={"error": repr(exc)})
    # the spec's metric is authoritative — normalize so RunResult.metric == score.metric
    return replace(score, metric=task.spec.metric)
