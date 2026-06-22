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
) -> list[RunResult]:
    """Compare ``candidate`` results to ``baseline`` results, paired by full key."""
    by_key = {_key(result): result for result in baseline}
    out: list[RunResult] = []
    for cand in candidate:
        base = by_key.get(_key(cand))
        if base is None:
            continue  # no baseline counterpart to compare against
        out.append(replace(cand, score=scorer.compare(cand.output, base.output)))
    return out
