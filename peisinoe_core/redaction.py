"""Redaction — mark sensitive data, render masked views of it.

Two halves: **marking** ("this data is sensitive") and **rendering**
("produce a masked view"). This module owns both. *Detecting* what is
sensitive stays with the consumer.

Nothing here is ever hashed. The model receives the real value, so a marked
and an unmarked value share one identity (the instance hash). Redaction is a
view applied *after* materialization — see ``get_safe`` on the materialized
parts.

Vocabulary is split by concern: **sensitive** is the marking side
(:func:`sensitive`, ``Param(sensitive=True)``); **redact** is the rendering
side (:data:`Redactor`, :func:`REDACT`, ``get_safe``).

A mark covers a whole value, or **spans** of a text value: a key inside a
user's message can be masked without masking the message.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .canonical import canonical_encode
from .content import InputValue, value_canonical
from .hashing import node_hash


@dataclass(frozen=True)
class Sensitive:
    """A value the consumer marks sensitive at call time.

    Recognized and **unwrapped at the resolve boundary** — it records the
    param as sensitive and forwards the bare value, so nothing downstream
    (substitution, hashing, materialization) ever carries a wrapper.

    ``spans`` is ``None`` for the whole value, or the parts of a text value
    that are sensitive. Spans are checked at that boundary too.
    """

    value: InputValue
    spans: tuple[tuple[int, int], ...] | None = None

    def __repr__(self) -> str:
        return f"Sensitive([REDACTED], spans={self.spans!r})"


def sensitive(value: InputValue, spans: Iterable[tuple[int, int]] | None = None) -> Sensitive:
    """Mark ``value`` sensitive for this resolve call — the call-time front door.

    Use for *contextual* sensitivity ("this value, this time"). For data that
    is *always* sensitive, declare it once with ``Param(sensitive=True)``.

    With ``spans``, only those parts of a text value are marked::

        sensitive("my key is sk-123", spans=[(10, 16)])

    Each span is ``(start, end)`` in characters, end excluded, as
    ``re.Match.span()`` returns it. Order does not matter, and spans that
    overlap or touch are one. No spans mark nothing, so a detector's result
    can be passed as it is.
    """
    return Sensitive(value, None if spans is None else tuple(spans))


@dataclass(frozen=True)
class RedactionContext:
    """What a :data:`Redactor` is handed.

    ``value`` is the real value being masked; the rest is provenance for
    richer strategies (partial masks, per-field policy, binary handling).
    """

    value: InputValue
    kind: str  # "text" | "blob" | "ref"
    param: str | None = None
    media_type: str | None = None
    section_path: str | None = None


#: A redaction strategy: a pure function from context to a mask string.
Redactor = Callable[[RedactionContext], str]


def REDACT(ctx: RedactionContext) -> str:
    """Default redactor — the constant ``[REDACTED]`` mask."""
    return "[REDACTED]"


def opaque_id(ctx: RedactionContext) -> str:
    """A stable, value-derived token.

    The same value always yields the same token, so occurrences correlate
    across a log without revealing the value. Built from the same canonical
    encoding + hash as every other identity in the core, so it is
    deterministic and cross-language stable.

    The token is an unsalted hash: anyone holding a candidate value can
    compute its token and confirm a match. For low-entropy values (emails,
    regions, account tiers) that makes the mask reversible by enumeration —
    use the default ``[REDACTED]`` mask, or a keyed redactor, when the value
    space is guessable.
    """
    digest = node_hash("redact", canonical_encode(value_canonical(ctx.value)))
    return f"<redacted:{digest[:8]}>"
