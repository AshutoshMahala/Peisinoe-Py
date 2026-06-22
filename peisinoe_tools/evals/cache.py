"""Response caching — avoid re-calling a model for an identical request.

The cache key is content-addressed over everything that determines the output:
the resolved prompt (``instance_hash``), the conversation ``prelude``, and the
run identity (``run_fingerprint`` — model / params / env). An ``instance_hash``
alone is unsafe across models, so the run fingerprint belongs in the key.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from peisinoe_core import Blob, Message, Part, Text

from .identity import eval_hash
from .runtime import ModelOutput


@runtime_checkable
class Cache(Protocol):
    """A response cache. ``get`` returns ``None`` on a miss."""

    def get(self, key: str) -> ModelOutput | None: ...

    def set(self, key: str, output: ModelOutput) -> None: ...


class InMemoryCache:
    """The default cache — a process-local dict."""

    def __init__(self) -> None:
        self._entries: dict[str, ModelOutput] = {}

    def get(self, key: str) -> ModelOutput | None:
        return self._entries.get(key)

    def set(self, key: str, output: ModelOutput) -> None:
        self._entries[key] = output


def cache_key(
    instance_hash: str, prelude: Sequence[Message], run_fingerprint: str | None
) -> str:
    """The content-addressed key for a (prompt, prelude, run) request."""
    return eval_hash(
        "cache",
        {
            "instance": instance_hash,
            "prelude": _prelude_hash(prelude),
            "run": run_fingerprint,
        },
    )


def _prelude_hash(prelude: Sequence[Message]) -> str | None:
    if not prelude:
        return None
    items = [
        [message.role or "", [_part_id(part) for part in message.parts]] for message in prelude
    ]
    return eval_hash("prelude", items)


def _part_id(part: Part) -> str:
    # Text/Blob are content-hashed; a not-yet-loaded Deferred falls back to its repr.
    if isinstance(part, (Text, Blob)):
        return part.sha
    return repr(part)
