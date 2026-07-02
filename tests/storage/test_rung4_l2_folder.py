"""Rung 4 — L2: a folder with ``index.md`` (+ private ``assets/``) is a unit.

Name = the folder name; embeds resolve relative to the folder; precedence is
``unit.yaml`` > ``index.md`` > ``BundleNotFound``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import BundleNotFound
from tests.storage._harness import assert_same_unit

FIXTURES = Path(__file__).parent / "fixtures"


def test_l2_folder_with_index_is_a_unit() -> None:
    loaded = load_unit(FIXTURES / "disclaimer")
    seal = (FIXTURES / "disclaimer" / "assets" / "seal.png").read_bytes()
    built = p.Unit(
        "disclaimer",  # name = FOLDER name, not "index"
        sections=(
            p.Static(
                "disclaimer",
                p.Text("Please read the disclaimer.\n\n"),
                p.Blob("image/png", seal),
            ),
        ),
    )
    assert_same_unit(loaded, built, {})
    assert loaded.name == "disclaimer"


def test_l2_embed_resolves_relative_to_folder() -> None:
    parts = load_unit(FIXTURES / "disclaimer").resolve({}).materialize()[0].parts
    assert [type(part).__name__ for part in parts] == ["Text", "Blob"]
    assert isinstance(parts[1], p.Blob) and parts[1].media_type == "image/png"


def test_l2_front_matter_name_overrides_folder(tmp_path: Path) -> None:
    unit_dir = tmp_path / "some_folder"
    unit_dir.mkdir()
    (unit_dir / "index.md").write_text("---\nname: chosen\n---\nHi.")
    loaded = load_unit(unit_dir)
    assert loaded.name == "chosen"


def test_folder_without_index_or_manifest_errors(tmp_path: Path) -> None:
    (tmp_path / "empty_unit").mkdir()
    with pytest.raises(BundleNotFound):
        load_unit(tmp_path / "empty_unit")


def test_unit_yaml_takes_precedence_over_index(tmp_path: Path) -> None:
    pytest.importorskip("yaml")  # unit.yaml needs the parser
    unit_dir = tmp_path / "both"
    unit_dir.mkdir()
    (unit_dir / "unit.yaml").write_text(
        'name: chosen\nsections:\n  - name: s\n    text: "from yaml"\n'
    )
    (unit_dir / "index.md").write_text("from index — ignored")
    loaded = load_unit(unit_dir)
    assert loaded.name == "chosen"  # unit.yaml won, not the index.md
    assert loaded.resolve({}).materialize_text() == "from yaml"


def test_missing_path_errors(tmp_path: Path) -> None:
    from peisinoe_tools.storage import FileMissing

    with pytest.raises(FileMissing):
        load_unit(tmp_path / "nope")
