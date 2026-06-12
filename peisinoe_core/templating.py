"""Placeholder syntax — shared by build-time validation and resolve.

Dependency-free so both :mod:`peisinoe_core.unit` and
:mod:`peisinoe_core.resolve` can import it without a cycle.

A placeholder is ``{{name}}`` where ``name`` is a Python-identifier-like
token. Inner whitespace is allowed (``{{ name }}``). A *whole-string*
placeholder — a value that is exactly one placeholder — is the signal to
forward an input value with its type intact (so binary flows down); an
*embedded* placeholder is substituted into surrounding text and requires a
scalar.
"""

from __future__ import annotations

import re

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
PLACEHOLDER_RE = re.compile(r"\{\{\s*(" + _NAME + r")\s*\}\}")
_WHOLE_RE = re.compile(r"\A\{\{\s*(" + _NAME + r")\s*\}\}\Z")


def extract_placeholders(s: str) -> list[str]:
    """All placeholder names in ``s``, in order of appearance (with repeats)."""
    return PLACEHOLDER_RE.findall(s)


def whole_placeholder(s: str) -> str | None:
    """If ``s`` is exactly one placeholder, return its name; else ``None``."""
    m = _WHOLE_RE.match(s)
    return m.group(1) if m else None
