"""Aggregation — summarize run results into per-group verdict statistics.

Groups results by a key (default: the metric) and reports, per group, the verdict
counts, ``n``, and ``pass_rate`` (``PASS / n``). The full ``counts`` are exposed
so any other rate is derivable.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .run import RunResult
from .scoring import Verdict


@dataclass(frozen=True)
class Aggregate:
    """Summary statistics for one group of results."""

    key: object  # the group key (e.g. a metric str, or a (metric, structure_hash) tuple)
    n: int
    counts: Mapping[str, int]  # verdict value -> count
    pass_rate: float  # PASS / n (n counts all results in the group)


def aggregate(
    results: Sequence[RunResult], *, by: Callable[[RunResult], object] | None = None
) -> list[Aggregate]:
    """Group ``results`` by ``by`` (default: metric) and summarize each group."""
    key_fn = by if by is not None else (lambda result: result.metric)
    groups: dict[object, list[RunResult]] = {}
    for result in results:
        groups.setdefault(key_fn(result), []).append(result)
    out: list[Aggregate] = []
    for key, group in groups.items():
        counts = Counter(result.score.verdict.value for result in group)
        n = len(group)
        passes = counts.get(Verdict.PASS.value, 0)
        out.append(Aggregate(key, n, dict(counts), passes / n if n else 0.0))
    return sorted(out, key=lambda agg: str(agg.key))
