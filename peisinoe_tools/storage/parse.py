"""Bring-your-own manifest parser resolution.

The loader never hard-imports YAML. Either the caller passes ``parse=`` (any
text→dicts/lists/scalars callable — ruamel, a JSON loader, …) or we lazily use
PyYAML *if installed*. This keeps ``[storage]`` optional and the core zero-dep;
the IR is JSON regardless (§11).
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import cast

from .errors import ParserUnavailable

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
