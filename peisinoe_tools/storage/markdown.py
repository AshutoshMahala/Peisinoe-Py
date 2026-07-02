"""Compile a content file's text into ordered content parts.

The loader's own small markdown subset: text with ``![alt](path)`` embeds. An
embed becomes a ``Blob`` — bytes read from ``path`` (relative to the file,
confined to the bundle root), media type from the extension via a *deterministic*
table (owned here, never the host's mime config, because ``media_type`` is
hashed). Text between embeds is kept **verbatim** after a global CRLF→LF +
trailing-newline strip; empty runs are dropped. One content file = one section =
these parts in document order (§14).

Not (yet) in the subset: link titles ``![a](p "t")``, angle-bracket paths, and
code-fence exemption — deliberately minimal; extend when a fixture needs it.
"""

from __future__ import annotations

import re
from pathlib import Path

from peisinoe_core import Blob, Content, Text

from .errors import FileMissing
from .paths import safe_join

_EMBED_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<path>[^)]*)\)")

#: Deterministic extension → media type. Owned by the loader (not the host's mime
#: config) because ``media_type`` is hashed — identity must be reproducible.
_MEDIA_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
}


def media_type_for(suffix: str) -> str:
    """Extension (with dot) → media type; unknown → ``application/octet-stream``."""
    return _MEDIA_TYPES.get(suffix.lower(), "application/octet-stream")


def normalize_text(raw: str) -> str:
    """CRLF/CR → LF, and strip trailing newlines."""
    return raw.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")


def read_parts(raw: str, *, root: Path, raw_text: bool = False) -> tuple[Content, ...]:
    """A content file's text → ordered ``Text``/``Blob`` parts in document order."""
    text = normalize_text(raw)
    parts: list[Content] = []
    pos = 0
    for match in _EMBED_RE.finditer(text):
        pre = text[pos : match.start()]
        if pre:
            parts.append(Text(pre, raw=raw_text))
        parts.append(_embed_blob(root, match.group("path").strip()))
        pos = match.end()
    tail = text[pos:]
    if tail:
        parts.append(Text(tail, raw=raw_text))
    if not parts:  # empty file — a Static needs at least one part
        parts.append(Text("", raw=raw_text))
    return tuple(parts)


def _embed_blob(root: Path, rel: str) -> Blob:
    file = safe_join(root, rel)
    if not file.is_file():
        raise FileMissing(f"embedded file not found: {rel!r}", path=rel)
    return Blob(media_type_for(file.suffix), file.read_bytes())
