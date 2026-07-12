"""YAML front-matter — per-block metadata + an optional declared signature.

Opt-in: a file with no leading ``---`` has no front-matter and needs no parser
(rung 1/2 stay parser-free). Front-matter carries block metadata (Storage.md
§15.4-15.5): ``tags`` (opaque labels, not hashed), ``name`` (identity override),
and — when the file *is* the unit — ``params``, the unit's **complete declared
signature** (same schema as ``unit.yaml``). A declared signature **scopes
substitution**: only declared names are holes; other ``{{…}}`` tokens are literal
content. ``params: {}`` = a fully literal file — which **retires** the old ``raw``
front-matter key. ``name``/``params`` apply only standalone (L1/L2); an
``include:``d file scopes against the *including* unit's signature. ``sensitive``
per *content* is deliberately absent — taint is a param attribute.
"""

from __future__ import annotations

from dataclasses import dataclass

from peisinoe_core import Param

from .coerce import build_markers, build_params, coerce_version
from .errors import FrontMatterError
from .parse import Parser, resolve_parser

_ALLOWED = {"name", "tags", "params", "markers", "version"}


@dataclass(frozen=True)
class FrontMatter:
    """Validated front-matter values (empty when there is no block)."""

    name: str | None = None
    tags: tuple[str, ...] = ()
    params: tuple[Param, ...] | None = None  # None = not declared → infer from {{…}}
    markers: dict[str, str | int | bool] | None = None  # opaque unit-level metadata
    #: Human-readable version label — read by the package index for addressing, NOT
    #: carried onto the ``Unit`` (unhashed, loader-owned; VersionAddressing §D2).
    version: str | None = None
    #: Declared ``type:`` per param (closed vocabulary) — drives binary-hole
    #: compilation (MultimodalInput §D6); never reaches the core.
    param_types: dict[str, str] | None = None


def split_front_matter(raw: str) -> tuple[str | None, str]:
    """Split a leading ``---`` … ``---`` block off ``raw`` → ``(front, body)``.

    A file whose FIRST line is ``---`` is treated as having front-matter (the
    Jekyll/Hugo convention — a leading blank line makes the whole file body);
    an opened-but-never-closed block is an error.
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
    raw_params = data.get("params")
    raw_markers = data.get("markers")
    raw_version = data.get("version")
    params, param_types = (
        build_params(raw_params) if raw_params is not None else (None, None)
    )
    return FrontMatter(
        name=_as_name(data.get("name")),
        tags=_as_tags(data.get("tags", [])),
        params=params,
        markers=build_markers(raw_markers, "front-matter") if raw_markers is not None else None,
        version=coerce_version(raw_version, "front-matter 'version'")
        if raw_version is not None
        else None,
        param_types=param_types,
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
