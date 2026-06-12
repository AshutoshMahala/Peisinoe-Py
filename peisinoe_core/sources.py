"""Content sources — how a :class:`~peisinoe_core.content.Ref`'s bytes are
loaded at materialize time.

The protocol is the extension point: S3, HTTP, or database sources are
consumer code. The core ships only :class:`FileSource` (stdlib, filesystem)
so it never gains a network dependency.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Protocol, runtime_checkable

from .content import Ref
from .errors import ContentLoadError, FingerprintMismatch


@runtime_checkable
class ContentSource(Protocol):
    def open(self, ref: Ref) -> bytes:
        """Return the referenced bytes.

        Raise :class:`~peisinoe_core.errors.ContentLoadError` on failure.
        Implementations MUST raise
        :class:`~peisinoe_core.errors.FingerprintMismatch` if
        ``ref.fingerprint`` is set and the loaded bytes do not match it.
        """
        ...


class FileSource:
    """Default source: ``ref.uri`` is a filesystem path.

    Accepts plain paths and ``file://`` URLs. Relative paths resolve
    against ``root`` (or the current directory). Verifies fingerprints.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else None

    def _path(self, uri: str) -> Path:
        raw = uri[len("file://") :] if uri.startswith("file://") else uri
        p = Path(raw)
        if not p.is_absolute() and self.root is not None:
            p = self.root / p
        return p

    def open(self, ref: Ref) -> bytes:
        path = self._path(ref.uri)
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ContentLoadError(f"could not load {ref.uri!r}: {exc}") from exc
        if ref.fingerprint is not None:
            actual = hashlib.sha256(data).hexdigest()
            if actual != ref.fingerprint:
                raise FingerprintMismatch(
                    f"{ref.uri!r}: expected fingerprint {ref.fingerprint}, got {actual}"
                )
        return data
