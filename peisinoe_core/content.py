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
from dataclasses import dataclass
from functools import cached_property

from .errors import InvalidInputType, UnhashableContent
from .hashing import hash_value

# Scalar input/bind/default values vs. the full value set a hole may hold.
Scalar = str | int


@dataclass(frozen=True)
class Text:
    """UTF-8 text. May contain ``{{placeholder}}`` tokens.

    ``raw=True`` skips substitution entirely — the part may contain literal
    ``{{`` (template examples, brace-heavy JSON) with no escaping.
    """

    text: str
    raw: bool = False

    @cached_property
    def sha(self) -> str:
        return hash_value("text", {"raw": 1 if self.raw else 0, "text": self.text})


@dataclass(frozen=True)
class Blob:
    """Inline binary content (image, audio, any bytes)."""

    media_type: str
    data: bytes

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
    sensitive: bool = False  # taint; never hashed (see redaction.py)

    @cached_property
    def sha(self) -> str:
        # `sensitive` is intentionally excluded: the model receives the real
        # value, so a marked and unmarked Input share one identity.
        return hash_value("input", {"param": self.param})


Content = Text | Blob | Ref | Input
Value = Scalar | Blob | Ref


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
    raise InvalidInputType(f"not a valid value type: {type(v).__name__}")
