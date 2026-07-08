"""Roles are an extensible enum: base (system/user/assistant/tool) + index.yaml
``roles:`` extensions. A part's ``role`` must be in that set (or absent = role-less).
The core stays free-string; the *vocabulary* is enforced at the storage layer (§4.4).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import UnknownRole, load

pytest.importorskip("yaml")


def _pkg(root: Path, assembly_role: str | None = None, index: str | None = None) -> Path:
    pkg = root / "app.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    role_line = f"    role: {assembly_role}\n" if assembly_role is not None else ""
    (pkg / "a.assembly.yaml").write_text(f"parts:\n  - name: p\n{role_line}    unit: u\n")
    if index is not None:
        (pkg / "index.yaml").write_text(index)
    return pkg


def test_base_role_is_accepted(tmp_path: Path) -> None:
    asm = load(_pkg(tmp_path, assembly_role="system"))["a"]
    assert asm.messages[0].role == "system"


def test_role_less_is_always_allowed(tmp_path: Path) -> None:
    asm = load(_pkg(tmp_path, assembly_role=None))["a"]
    assert asm.messages[0].role is None


def test_undeclared_role_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(UnknownRole):
        load(_pkg(tmp_path, assembly_role="prompt"))["a"]


def test_declared_role_via_index_is_accepted(tmp_path: Path) -> None:
    asm = load(_pkg(tmp_path, assembly_role="prompt", index="roles: [prompt, negative]\n"))["a"]
    assert asm.messages[0].role == "prompt"


def test_typo_role_is_caught(tmp_path: Path) -> None:
    # `systme` is not a declared role → error, instead of silently a new free-form role.
    with pytest.raises(UnknownRole):
        load(_pkg(tmp_path, assembly_role="systme"))["a"]
