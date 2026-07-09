"""Rung 8 — diagnostics: every storage error carries a valid ``E.Load.*`` code, and
validation the *core* owns (bind coverage, etc.) is delegated, not re-implemented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import errors as E

_STORAGE_ERRORS = [
    E.ParserUnavailable,
    E.PathEscape,
    E.FileMissing,
    E.FrontMatterError,
    E.BundleNotFound,
    E.ManifestError,
    E.SectionKindError,
    E.ContentError,
    E.UnitNotFound,
    E.DuplicateUnit,
    E.CircularReference,
    E.ImportNotFound,
    E.InvalidName,
    E.UnknownRole,
    E.InvalidRef,
    E.RefMismatch,
    E.AmbiguousVersion,
    E.VersionNotFound,
]


@pytest.mark.parametrize("cls", _STORAGE_ERRORS)
def test_error_carries_a_valid_load_code(cls: type[E.StorageError]) -> None:
    err = cls("boom")
    assert err.diagnostic is not None
    assert str(err.diagnostic.code).startswith("peisinoe:E.Load.")


def test_abstract_base_has_no_code() -> None:
    err = E.StorageError("bare")  # never raised in practice; must not crash
    assert err.diagnostic is None


def test_bind_coverage_is_delegated_to_core(tmp_path: Path) -> None:
    # A part bind that misses a required param is caught by the CORE (the loader does
    # not re-implement bind validation, per the plan's delegated-to-core table).
    pytest.importorskip("yaml")
    from peisinoe_core.errors import PeisinoeError
    from peisinoe_tools.storage import load

    pkg = tmp_path / "d.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("Hi {{name}}.")  # unit 'u' requires 'name'
    (pkg / "a.assembly.yaml").write_text("parts:\n  - name: system\n    unit: u\n    bind: {}\n")
    with pytest.raises(PeisinoeError):
        load(pkg)["a"]


def test_malformed_yaml_is_a_coded_manifest_error(tmp_path: Path) -> None:
    # A raw yaml.ParserError names neither the file nor an E.Load.* code.
    pytest.importorskip("yaml")
    from peisinoe_tools.storage import load

    pkg = tmp_path / "d.prompt"
    pkg.mkdir()
    (pkg / "a.assembly.yaml").write_text("{invalid yaml\n")
    with pytest.raises(E.ManifestError) as exc:
        load(pkg)["a"]
    assert "a.assembly.yaml" in str(exc.value)


def test_malformed_unit_yaml_is_a_coded_manifest_error(tmp_path: Path) -> None:
    pytest.importorskip("yaml")
    from peisinoe_tools.storage import load_unit

    unit = tmp_path / "u"
    unit.mkdir()
    (unit / "unit.yaml").write_text("sections: [::\n")
    with pytest.raises(E.ManifestError) as exc:
        load_unit(unit)
    assert "unit.yaml" in str(exc.value)


def test_malformed_front_matter_yaml_is_a_coded_error(tmp_path: Path) -> None:
    pytest.importorskip("yaml")
    from peisinoe_tools.storage import load_unit

    (tmp_path / "u.md").write_text("---\n{bad: [\n---\nHi.")
    with pytest.raises(E.FrontMatterError):
        load_unit(tmp_path / "u.md")


def test_undecodable_file_is_a_coded_error(tmp_path: Path) -> None:
    # Non-UTF-8 bytes must surface as a coded ManifestError, not a raw
    # UnicodeDecodeError (the read is inside the coded-diagnostic contract).
    pytest.importorskip("yaml")
    from peisinoe_tools.storage import load_unit

    unit = tmp_path / "u"
    unit.mkdir()
    (unit / "unit.yaml").write_bytes(b"\xff\xfe not utf-8")
    with pytest.raises(E.ManifestError):
        load_unit(unit)


def test_bom_in_unit_yaml_is_tolerated(tmp_path: Path) -> None:
    # A UTF-8 BOM (Windows editors) must not break manifest parsing — stripped
    # uniformly at the read boundary, so a BYO parser never sees it.
    pytest.importorskip("yaml")
    from peisinoe_tools.storage import load_unit

    unit = tmp_path / "u"
    unit.mkdir()
    (unit / "unit.yaml").write_text(
        "﻿name: u\nsections:\n  - name: s\n    text: hi\n", encoding="utf-8"
    )
    loaded = load_unit(unit)
    assert loaded.name == "u"
    assert loaded.resolve({}).materialize_text() == "hi"
