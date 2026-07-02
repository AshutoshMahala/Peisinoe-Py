"""Rung 0 — the loader scaffolding: BYO parser + safe path resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import PathEscape
from peisinoe_tools.storage.parse import resolve_parser
from peisinoe_tools.storage.paths import safe_join


def test_safe_join_resolves_within_root(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    assert safe_join(tmp_path, "sub") == (tmp_path / "sub").resolve()


def test_safe_join_refuses_dotdot_escape(tmp_path: Path) -> None:
    with pytest.raises(PathEscape):
        safe_join(tmp_path, "../secret")


def test_safe_join_refuses_absolute(tmp_path: Path) -> None:
    with pytest.raises(PathEscape):
        safe_join(tmp_path, "/etc/passwd")


def test_resolve_parser_returns_given_parser() -> None:
    def parser(_: str) -> object:
        return {}

    assert resolve_parser(parser) is parser
