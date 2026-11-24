"""Content parts — *what* a piece of a prompt is, independent of how it
joined the composition.

Four kinds: :class:`Text` (the only kind that participates in
substitution), :class:`Blob` (inline bytes), :class:`Ref` (external bytes
by reference), and :class:`Input` (a typed hole filled by an input value
at resolve time — how non-text inputs enter a prompt).

Every part is frozen and exposes ``.sha``, the per-node Merkle primitive.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, cast

from .errors import InvalidInputType, UnhashableContent
from .hashing import hash_value

if TYPE_CHECKING:
    from .redaction import Redactor

# Scalar input/bind/default values vs. the full value set a hole may hold.
Scalar = str | int


@dataclass(frozen=True)
class Segment:
    """A span of resolved text — a literal chunk or a substituted value.

    ``sensitive`` marks a substituted span whose param carried taint; ``param``
    is the source param of a substituted span (``None`` for literal chunks).
    Segments live only on *materialized* text and never enter a hash — they
    drive targeted redaction (see :meth:`Text.get_safe`).
    """

    text: str
    sensitive: bool = False
    param: str | None = None

    def __repr__(self) -> str:
        shown = "[REDACTED]" if self.sensitive else self.text
        return f"Segment({shown!r}, sensitive={self.sensitive}, param={self.param!r})"


@dataclass(frozen=True)
class Text:
    """UTF-8 text. May contain ``{{placeholder}}`` tokens.

    ``raw=True`` skips substitution entirely — the part may contain literal
    ``{{`` (template examples, brace-heavy JSON) with no escaping.

    A *materialized* text part also carries ``segments`` (literal + value
    spans with taint); a *template* text leaves it ``None``. Segments never
    enter :attr:`sha` — identity is over ``text`` only.
    """

    text: str
    raw: bool = False
    # Non-identity metadata: excluded from __eq__/__hash__ (like .sha, keyed on
    # text+raw) and never serialized into a hash.
    segments: tuple[Segment, ...] | None = field(default=None, compare=False)

    @cached_property
    def sha(self) -> str:
        return hash_value("text", {"raw": 1 if self.raw else 0, "text": self.text})

    def get_raw(self) -> str:
        """The real text — a deliberate, auditable exposure of any sensitive value."""
        return self.text

    def get_safe(self, redactor: Redactor | None = None) -> str:
        """The text with sensitive spans masked by ``redactor`` (default ``[REDACTED]``).

        The safe view, for logs and displays; non-sensitive spans pass through.
        """
        if not self.segments:
            return self.text
        from .redaction import REDACT, RedactionContext

        r = redactor or REDACT
        return "".join(
            r(RedactionContext(value=s.text, kind="text", param=s.param)) if s.sensitive else s.text
            for s in self.segments
        )

    def __repr__(self) -> str:
        # Never leak a sensitive value through an accidental print/log.
        shown = self.get_safe() if self.segments else self.text
        return f"Text({shown!r}, raw={self.raw})"


@dataclass(frozen=True)
class Blob:
    """Inline binary content (image, audio, any bytes)."""

    media_type: str
    data: bytes
    # Non-identity, output-only taint (set during materialization); excluded
    # from __eq__/__hash__ and from .sha, like Text.segments.
    sensitive: bool = field(default=False, compare=False)

    @cached_property
    def fingerprint(self) -> str:
        """SHA256 hex digest of the raw bytes."""
        return hashlib.sha256(self.data).hexdigest()

    @cached_property
    def sha(self) -> str:
        # Hash by (media_type, fingerprint): the fingerprint already covers
        # the bytes, so large blobs are not re-hashed in two places, and a
        # Blob and a Ref to the same bytes hash symmetrically (modulo tag).
        return hash_value("blob", {"media_type": self.media_type, "fingerprint": self.fingerprint})

    def get_raw(self) -> str:
        """A text-view descriptor — binary has no text; the bytes are in ``data``."""
        return f"<{self.media_type}>"

    def get_safe(self, redactor: Redactor | None = None) -> str:
        """Masked descriptor for a text view: a redaction marker when sensitive."""
        if not self.sensitive:
            return f"<{self.media_type}>"
        from .redaction import REDACT, RedactionContext

        r = redactor or REDACT
        return r(RedactionContext(value=self, kind="blob", media_type=self.media_type))

    def __repr__(self) -> str:
        tag = ", sensitive" if self.sensitive else ""
        return f"Blob({self.media_type!r}, {len(self.data)} bytes{tag})"


@dataclass(frozen=True)
class Ref:
    """External content by reference.

    ``uri`` is transport metadata (a path, ``s3://…``, ``https://…``) and is
    **never hashed**. ``fingerprint`` (SHA256 hex of the referenced bytes,
    supplied by the producer or a future lockfile) is required to hash
    without loading.
    """

    media_type: str
    uri: str
    fingerprint: str | None = None

    @cached_property
    def sha(self) -> str:
        if self.fingerprint is None:
            raise UnhashableContent(
                f"Ref to {self.uri!r} has no fingerprint; cannot hash without loading "
                f"(provide fingerprint, or use a lockfile)"
            )
        return hash_value("ref", {"media_type": self.media_type, "fingerprint": self.fingerprint})


@dataclass(frozen=True)
class Input:
    """A typed hole filled by an input value at resolve time.

    ``{{placeholders}}`` work only inside text; an ``Input`` part stands
    alone in the part sequence and is how a :class:`Blob`/:class:`Ref`
    input flows into a prompt. ``param`` must be a declared param of the
    enclosing unit.
    """

    param: str

    @cached_property
    def sha(self) -> str:
        return hash_value("input", {"param": self.param})


Content = Text | Blob | Ref | Input
# A list of str is an ordered list of Arrange item keys (multi-select + order).
# A non-empty list of Blob/Ref is an ordered binary sequence — it fills one
# Input hole as N ordered parts (variadic inputs, e.g. FLUX's "up to 8 refs").
Value = Scalar | Blob | Ref | tuple[str, ...] | tuple[Blob | Ref, ...]
#: What a CALLER may pass as an input or bind value: ``Value`` plus plain
#: sequences (the documented spelling — ``[img_a, img_b]``; ``Sequence`` is
#: covariant, so homogeneous ``list[Blob]`` etc. type-check). Normalized to the
#: immutable tuple-only ``Value`` at the resolve/hash boundary; nothing
#: downstream ever sees a list.
InputValue = Scalar | Blob | Ref | Sequence[str] | Sequence[Blob | Ref]


def normalize_value(v: InputValue) -> Value:
    """Fold the caller spelling into ``Value``: any sequence becomes a tuple."""
    if isinstance(v, (str, int, Blob, Ref)):
        return v
    return cast("Value", tuple(v))


def value_canonical(v: object) -> dict[str, object]:
    """Canonical, type-tagged representation of a bind/default/input value.

    Distinct tags ensure ``"5"`` (str) and ``5`` (int) never alias, and a
    binary value is represented by its content sha. Raises
    :class:`InvalidInputType` for ``bool``, ``float``, or anything else.
    """
    if isinstance(v, bool):
        raise InvalidInputType(f"bool is not a valid value: {v!r}")
    if isinstance(v, str):
        return {"s": v}
    if isinstance(v, int):
        return {"i": v}
    if isinstance(v, Blob):
        return {"blob": v.sha}
    if isinstance(v, Ref):
        return {"ref": v.sha}
    if isinstance(v, (tuple, list)):  # key list / binary sequence (list normalized)
        return {"list": [value_canonical(x) for x in v]}
    raise InvalidInputType(f"not a valid value type: {type(v).__name__}")
