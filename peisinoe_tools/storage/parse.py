"""Bring-your-own manifest parser resolution.

The loader never hard-imports YAML. Either the caller passes ``parse=`` (any
text→dicts/lists/scalars callable — ruamel, a JSON loader, …) or we lazily use
PyYAML *if installed*. This keeps ``[storage]`` optional and the core zero-dep;
the IR is JSON regardless (§11).
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import cast

from .errors import ManifestError, ParserUnavailable, StorageError

#: A manifest parser: source text → dicts / lists / scalars.
Parser = Callable[[str], object]


def resolve_parser(parse: Parser | None) -> Parser:
    """Return ``parse`` if given; else PyYAML's ``safe_load``; else raise."""
    if parse is not None:
        return parse
    try:
        yaml = importlib.import_module("yaml")
    except ImportError as exc:
        raise ParserUnavailable() from exc
    return cast(Parser, yaml.safe_load)


def parse_file(parse: Parser | None, path: Path) -> object:
    """Read and parse ``path``, wrapping any parser exception with the file's path.

    A raw ``yaml.ParserError`` names neither the file nor a ``E.Load.*`` code;
    this keeps malformed manifests inside the coded-diagnostic contract.
    """
    parser = resolve_parser(parse)
    text = path.read_text(encoding="utf-8")
    try:
        return parser(text)
    except StorageError:
        raise
    except Exception as exc:
        raise ManifestError(f"could not parse {path.name}: {exc}", path=str(path)) from exc
