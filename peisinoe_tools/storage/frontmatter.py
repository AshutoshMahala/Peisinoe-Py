"""YAML front-matter — per-block metadata (``name`` / ``tags`` / ``raw``).

Opt-in: a file with no leading ``---`` has no front-matter and needs no parser
(rung 1/2 stay parser-free). Front-matter carries *block metadata only*, never
structure (Storage.md §15.4-15.5): ``tags`` (opaque labels, not hashed), ``raw``
(``Text(raw=)``, hashed), and ``name`` (identity override; used only when the file
is a standalone unit). ``sensitive`` is deliberately absent — taint is a *param*
attribute, not content metadata (§18.5).
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import FrontMatterError
from .parse import Parser, resolve_parser

_ALLOWED = {"name", "tags", "raw"}


@dataclass(frozen=True)
class FrontMatter:
    """Validated front-matter values (empty when there is no block)."""

    name: str | None = None
    tags: tuple[str, ...] = ()
    raw: bool = False


def split_front_matter(raw: str) -> tuple[str | None, str]:
    """Split a leading ``---`` … ``---`` block off ``raw`` → ``(front, body)``.

    A file whose first non-empty line is ``---`` is treated as having front-matter
    (Jekyll/Hugo convention); an opened-but-never-closed block is an error.
    """
    raw = raw.lstrip("﻿")  # a UTF-8 BOM is an encoding artifact, never content
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None, raw
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1 :])
    raise FrontMatterError("front-matter opened with '---' but was never closed")


def parse_front_matter(front: str, parse: Parser | None) -> FrontMatter:
    """Parse and validate a front-matter block into a :class:`FrontMatter`."""
    parser = resolve_parser(parse)
    try:
        data = parser(front)
    except FrontMatterError:
        raise
    except Exception as exc:  # a parser exception is a diagnostic, not a crash
        raise FrontMatterError(f"could not parse front-matter: {exc}") from exc
    if data is None:  # empty block
        return FrontMatter()
    if not isinstance(data, dict):
        raise FrontMatterError("front-matter must be a mapping")
    unknown = set(data) - _ALLOWED
    if unknown:
        raise FrontMatterError(f"unknown front-matter key(s): {sorted(map(str, unknown))}")
    return FrontMatter(
        name=_as_name(data.get("name")),
        tags=_as_tags(data.get("tags", [])),
        raw=_as_raw(data.get("raw", False)),
    )


def _as_name(value: object) -> str | None:
    if value is None or isinstance(value, str):
        return value
    raise FrontMatterError(f"front-matter 'name' must be a string, got {type(value).__name__}")


def _as_tags(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(tag, str) for tag in value):
        raise FrontMatterError(
            "front-matter 'tags' must be a list of strings "
            "(quote ambiguous values like 'on'/'off' — the Norway problem)"
        )
    return tuple(value)


def _as_raw(value: object) -> bool:
    if isinstance(value, bool):
        return value
    raise FrontMatterError(f"front-matter 'raw' must be true/false, got {type(value).__name__}")
