"""Datasets — rows of inputs/expected that cross or pin the variant space.

A :class:`Row` is one example: ``inputs`` fill the prompt, ``expected`` is the
reference for scoring. ``prelude`` carries prior conversation turns (static
priming — prepended before the final prompt in *one* model call, never a turn
loop we drive). A dataset is just a ``Sequence[Row]`` (bring-your-own);
:func:`from_records` builds rows from plain dicts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from peisinoe_core import Message, Value


@dataclass(frozen=True)
class Row:
    """One dataset example."""

    id: str
    inputs: Mapping[str, Value] = field(default_factory=dict)
    expected: object = None
    metadata: Mapping[str, object] = field(default_factory=dict)
    split: str | None = None
    source: str | None = None
    dataset_version: str | None = None
    mocks: object = None  # carried for 2c (mock-honoring); opaque here
    prelude: tuple[Message, ...] = ()  # prior turns (static priming)


_RESERVED = frozenset(
    {
        "id",
        "inputs",
        "expected",
        "metadata",
        "split",
        "source",
        "dataset_version",
        "mocks",
        "prelude",
    }
)


def from_records(records: Sequence[Mapping[str, object]]) -> list[Row]:
    """Build rows from dicts.

    ``inputs`` is the explicit ``"inputs"`` mapping, or — if absent — every
    non-reserved key. ``id`` defaults to the record's index.
    """
    rows: list[Row] = []
    for index, record in enumerate(records):
        explicit = record.get("inputs")
        inputs = explicit if isinstance(explicit, Mapping) else {
            k: v for k, v in record.items() if k not in _RESERVED
        }
        meta = record.get("metadata")
        rows.append(
            Row(
                id=str(record.get("id", index)),
                inputs=dict(inputs),  # type: ignore[arg-type]
                expected=record.get("expected"),
                metadata=dict(meta) if isinstance(meta, Mapping) else {},
                split=_str_or_none(record.get("split")),
                source=_str_or_none(record.get("source")),
                dataset_version=_str_or_none(record.get("dataset_version")),
                mocks=record.get("mocks"),
                prelude=_prelude(record.get("prelude")),
            )
        )
    return rows


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _prelude(value: object) -> tuple[Message, ...]:
    if isinstance(value, Sequence) and not isinstance(value, str):
        return tuple(m for m in value if isinstance(m, Message))
    return ()
