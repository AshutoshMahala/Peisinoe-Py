"""Rung 11 — the round-3 slice at the storage layer.

Assembly `params:` (defaults for bind-swallowed inputs) + `markers:` at assembly /
slot / unit level (opaque, unhashed, transported to `Message.markers`) + the
`developer` base role + the name/label lexical rule.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import load, load_unit
from peisinoe_tools.storage.errors import InvalidName

pytest.importorskip("yaml")


def _pkg(tmp_path: Path) -> Path:
    pkg = tmp_path / "app.prompt"
    pkg.mkdir()
    (pkg / "greet.md").write_text(
        "---\nparams:\n  mode:\n    default: fast\nmarkers:\n  owner: team-x\n---\nmode={{mode}}"
    )
    (pkg / "a.assembly.yaml").write_text(
        "params:\n"
        "  mode:\n"
        "    default: fast\n"
        "markers:\n"
        "  description: demo assembly\n"
        "parts:\n"
        "  - name: p\n"
        "    role: developer\n"
        "    unit: greet\n"
        "    markers:\n"
        "      cache: breakpoint\n"
        "    bind:\n"
        '      mode: "{{mode}}"\n'
    )
    return pkg


def test_slice_end_to_end(tmp_path: Path) -> None:
    pkg = load(_pkg(tmp_path))
    asm = pkg["a"]
    # developer is a base role now
    assert asm.messages[0].role == "developer"
    # assembly markers + unit markers (opaque, introspectable)
    assert dict(asm.markers) == {"description": "demo assembly"}
    assert dict(pkg.unit("greet").markers) == {"owner": "team-x"}
    # assembly default fills the bind-swallowed input
    r = asm.resolve({})
    assert r.materialize_text() == "mode=fast"
    # slot markers ride to the materialized message
    [msg] = r.materialize()
    assert dict(msg.markers) == {"cache": "breakpoint"}


def test_marker_must_be_scalar(tmp_path: Path) -> None:
    pkg = tmp_path / "m.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "a.assembly.yaml").write_text(
        "parts:\n  - name: p\n    unit: u\n    markers:\n      bad: [1, 2]\n"
    )
    from peisinoe_tools.storage.errors import ManifestError

    with pytest.raises(ManifestError):
        load(pkg)["a"]


def test_invalid_unit_filename_rejected(tmp_path: Path) -> None:
    pkg = tmp_path / "n.prompt"
    pkg.mkdir()
    (pkg / "bad name.md").write_text("hi")  # space breaks the lexical rule
    with pytest.raises(InvalidName):
        load(pkg)


def test_invalid_part_name_rejected(tmp_path: Path) -> None:
    pkg = tmp_path / "o.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "a.assembly.yaml").write_text('parts:\n  - name: "has space"\n    unit: u\n')
    with pytest.raises(InvalidName):
        load(pkg)["a"]


def test_invalid_role_extension_rejected(tmp_path: Path) -> None:
    pkg = tmp_path / "q.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "index.yaml").write_text('roles: ["bad role"]\n')
    with pytest.raises(InvalidName):
        load(pkg)


def test_dotted_names_allowed(tmp_path: Path) -> None:
    # harmony-style dotted labels (functions.get_weather) pass the rule
    pkg = tmp_path / "d.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "index.yaml").write_text("roles: [functions.get_weather]\n")
    (pkg / "a.assembly.yaml").write_text(
        "parts:\n  - name: p\n    role: functions.get_weather\n    unit: u\n"
    )
    assert load(pkg)["a"].messages[0].role == "functions.get_weather"


def test_int_marker_key_rejected(tmp_path: Path) -> None:
    # YAML `1: x` gives an int key — must be a coded error, not a silent str().
    pkg = tmp_path / "k.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "a.assembly.yaml").write_text(
        "parts:\n  - name: p\n    unit: u\n    markers:\n      1: x\n"
    )
    from peisinoe_tools.storage.errors import ManifestError

    with pytest.raises(ManifestError):
        load(pkg)["a"]


def test_unreferenced_assembly_param_rejected(tmp_path: Path) -> None:
    # assembly inputs are inferred from binds; a declared param nothing binds is
    # an authoring mistake (rename-drift shape) -> loader error with guidance
    pkg = tmp_path / "r.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi {{mode}}")
    (pkg / "a.assembly.yaml").write_text(
        "params:\n  moed:\n    default: fast\n"  # typo'd declaration
        "parts:\n  - name: p\n    unit: u\n    bind:\n      mode: \"{{mode}}\"\n"
    )
    from peisinoe_tools.storage.errors import ManifestError

    with pytest.raises(ManifestError):
        load(pkg)["a"]


def test_front_matter_markers_on_bare_unit(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\nmarkers:\n  note: keep\n---\nHi.")
    assert dict(load_unit(tmp_path / "u.md").markers) == {"note": "keep"}

