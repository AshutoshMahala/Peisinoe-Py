"""Pairwise comparison — score a candidate output against a baseline.

For when absolute correctness is hard but "A is better than B" is easy. A
:class:`PairwiseScorer` (bring-your-own — often an LLM judge) compares two
recorded outputs; :func:`pairwise` pairs a candidate run against a baseline run
by their full result key and produces one comparison result per pair. Passive: it
compares *recorded* outputs — it does not drive a tournament.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol, runtime_checkable

from .identity import eval_hash
from .run import RunResult
from .runtime import ModelOutput
from .scoring import Score


@runtime_checkable
class PairwiseScorer(Protocol):
    """Compares a candidate output to a baseline (PASS = candidate preferred)."""

    @property
    def identity(self) -> object: ...

    def compare(self, candidate: ModelOutput, baseline: ModelOutput) -> Score: ...


def _key(result: RunResult) -> tuple[str, str, str | None, int]:
    return (result.structure_hash, result.eval_spec_hash, result.row_id, result.repeat_index)


def pairwise(
    candidate: Sequence[RunResult],
    baseline: Sequence[RunResult],
    scorer: PairwiseScorer,
    *,
    baseline_id: str,
) -> list[RunResult]:
    """Compare ``candidate`` results to ``baseline`` results, paired by full key.

    The returned results carry a **distinct** ``eval_spec_hash`` (minted from the
    candidate's spec hash + the scorer's identity + ``baseline_id``) and the
    comparison metric — so a pairwise-judge result is never confused with an
    absolute eval, and comparing one candidate against *different* baselines yields
    *different* identities. ``baseline_id`` identifies which baseline this is (a
    model id / run id) — required, since results don't yet carry run identity.
    """
    if not baseline_id:
        raise ValueError("pairwise requires a non-empty baseline_id to identify the baseline")
    by_key = {_key(result): result for result in baseline}
    out: list[RunResult] = []
    for cand in candidate:
        base = by_key.get(_key(cand))
        if base is None:
            continue  # no baseline counterpart to compare against
        score = scorer.compare(cand.output, base.output)
        pairwise_hash = eval_hash(
            "pairwise-spec",
            {"candidate": cand.eval_spec_hash, "scorer": scorer.identity, "baseline": baseline_id},
        )
        out.append(replace(cand, eval_spec_hash=pairwise_hash, metric=score.metric, score=score))
    return out
