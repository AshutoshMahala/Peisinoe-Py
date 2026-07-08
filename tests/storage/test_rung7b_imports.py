"""Rung 7b — cross-package imports (pinned) via ``index.yaml``.

A package imports a unit from another ``.prompt`` package by name, pinned to its
``full_version()``. The loader recomputes and asserts the pin; a mismatch or a
missing package/unit is an error. Pins in tests are computed live (no hardcoded
hashes to drift).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import CircularReference, ImportNotFound, ImportPinMismatch, load

pytest.importorskip("yaml")


def _make_lib(root: Path) -> Path:
    lib = root / "_lib.prompt"
    lib.mkdir()
    (lib / "disclaimer.md").write_text("Disclaimer for {{region}}.")
    return lib


def _make_consumer(root: Path, version: str, from_path: str = "../_lib.prompt") -> Path:
    app = root / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        f"imports:\n"
        f"  Disclaimer:\n"
        f"    from: {from_path}\n"
        f"    unit: disclaimer\n"
        f'    version: "{version}"\n'
    )
    (app / "main.assembly.yaml").write_text(
        "parts:\n  - name: system\n    unit: Disclaimer\n    bind:\n      region: \"{{region}}\"\n"
    )
    return app


def test_import_happy_path(tmp_path: Path) -> None:
    lib = _make_lib(tmp_path)
    pin = load(lib).unit("disclaimer").full_version()
    app = _make_consumer(tmp_path, pin)
    asm = load(app)["main"]
    messages = asm.resolve({"region": "EU"}).materialize()
    text = "".join(part.text for part in messages[0].parts if isinstance(part, p.Text))
    assert text == "Disclaimer for EU."


def test_import_is_the_same_unit(tmp_path: Path) -> None:
    lib = _make_lib(tmp_path)
    lib_unit = load(lib).unit("disclaimer")
    app = _make_consumer(tmp_path, lib_unit.full_version())
    imported = load(app).unit("Disclaimer")
    assert imported.full_version() == lib_unit.full_version()


def test_import_pin_mismatch(tmp_path: Path) -> None:
    _make_lib(tmp_path)
    app = _make_consumer(tmp_path, version="deadbeef")  # wrong pin
    with pytest.raises(ImportPinMismatch):
        load(app).unit("Disclaimer")


def test_import_package_not_found(tmp_path: Path) -> None:
    _make_lib(tmp_path)
    app = _make_consumer(tmp_path, version="x", from_path="../nope.prompt")
    with pytest.raises(ImportNotFound):
        load(app).unit("Disclaimer")


def test_import_unit_not_found(tmp_path: Path) -> None:
    _make_lib(tmp_path)
    app = tmp_path / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        'imports:\n  Missing:\n    from: ../_lib.prompt\n    unit: nope\n    version: "x"\n'
    )
    with pytest.raises(ImportNotFound):
        load(app).unit("Missing")


def test_local_unit_childs_an_imported_unit(tmp_path: Path) -> None:
    lib = _make_lib(tmp_path)
    pin = load(lib).unit("disclaimer").full_version()
    app = tmp_path / "app.prompt"
    (app / "wrapper").mkdir(parents=True)
    (app / "index.yaml").write_text(
        "imports:\n  Disclaimer:\n    from: ../_lib.prompt\n    unit: disclaimer\n"
        f'    version: "{pin}"\n'
    )
    (app / "wrapper" / "unit.yaml").write_text(
        "params:\n  region:\n"
        "sections:\n  - name: d\n    unit: Disclaimer\n"
        '    bind:\n      region: "{{region}}"\n'
    )
    wrapper = load(app).unit("wrapper")
    text = wrapper.resolve({"region": "US"}).materialize_text()
    assert text == "Disclaimer for US."


def _write_pkg(folder: Path, index: str, units: dict[str, str]) -> None:
    folder.mkdir()
    (folder / "index.yaml").write_text(index)
    for name, unit_yaml in units.items():
        (folder / name).mkdir()
        (folder / name / "unit.yaml").write_text(unit_yaml)


def test_cross_package_cycle_is_a_coded_error_not_a_hang(tmp_path: Path) -> None:
    # a.ping -> imports b.pong -> imports a.ping: previously infinite recursion
    # (each import built a FRESH Package with an empty _building guard). With the
    # shared instance cache, the loop reaches the SAME Package and the in-progress
    # guard raises a coded CircularReference. Pins are never reached, so dummies ok.
    _write_pkg(
        tmp_path / "a.prompt",
        'imports:\n  Pong:\n    from: ../b.prompt\n    unit: pong\n    version: "x"\n',
        {"ping": "sections:\n  - name: s\n    unit: Pong\n    bind: {}\n"},
    )
    _write_pkg(
        tmp_path / "b.prompt",
        'imports:\n  Ping:\n    from: ../a.prompt\n    unit: ping\n    version: "x"\n',
        {"pong": "sections:\n  - name: s\n    unit: Ping\n    bind: {}\n"},
    )
    with pytest.raises(CircularReference):
        load(tmp_path / "a.prompt").unit("ping")


def test_mutual_package_imports_without_unit_cycle_are_fine(tmp_path: Path) -> None:
    # Packages may import from each other as long as no UNIT dependency loops —
    # resolution is lazy, so only actually-referenced chains matter.
    (tmp_path / "b.prompt").mkdir()
    (tmp_path / "b.prompt" / "greet.md").write_text("hello from b")
    (tmp_path / "b.prompt" / "index.yaml").write_text(
        'imports:\n  FromA:\n    from: ../a.prompt\n    unit: hello\n    version: "unused"\n'
    )
    greet_pin = load(tmp_path / "b.prompt").unit("greet").full_version()
    (tmp_path / "a.prompt").mkdir()
    (tmp_path / "a.prompt" / "hello.md").write_text("hello from a")
    (tmp_path / "a.prompt" / "index.yaml").write_text(
        f'imports:\n  FromB:\n    from: ../b.prompt\n    unit: greet\n    version: "{greet_pin}"\n'
    )
    (tmp_path / "a.prompt" / "x").mkdir()
    (tmp_path / "a.prompt" / "x" / "unit.yaml").write_text(
        "sections:\n  - name: s\n    unit: FromB\n    bind: {}\n"
    )
    unit = load(tmp_path / "a.prompt").unit("x")
    assert unit.resolve({}).materialize_text() == "hello from b"
