"""Result storage — a minimal protocol and an in-memory default.

The store is a passive sink: ``put`` a result, read them back with ``all`` /
``get``. Persistence backends are bring-your-own (implement the protocol).
Raw/safe redaction across artifacts is a later (2c) concern.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from .run import RunResult


@runtime_checkable
class ResultStore(Protocol):
    """A passive sink for run results."""

    def put(self, result: RunResult) -> None: ...

    def all(self) -> list[RunResult]: ...


class InMemoryResultStore:
    """The default store — keeps results in a list, with filtered ``get``."""

    def __init__(self) -> None:
        self._results: list[RunResult] = []

    def put(self, result: RunResult) -> None:
        self._results.append(result)

    def extend(self, results: Iterable[RunResult]) -> None:
        self._results.extend(results)

    def all(self) -> list[RunResult]:
        return list(self._results)

    def get(
        self,
        *,
        structure_hash: str | None = None,
        eval_spec_hash: str | None = None,
        metric: str | None = None,
        row_id: str | None = None,
        repeat_index: int | None = None,
    ) -> list[RunResult]:
        return [
            r
            for r in self._results
            if (structure_hash is None or r.structure_hash == structure_hash)
            and (eval_spec_hash is None or r.eval_spec_hash == eval_spec_hash)
            and (metric is None or r.metric == metric)
            and (row_id is None or r.row_id == row_id)
            and (repeat_index is None or r.repeat_index == repeat_index)
        ]
