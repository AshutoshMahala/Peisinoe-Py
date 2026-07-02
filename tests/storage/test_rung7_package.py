"""Rung 7 — the package: ``load(.prompt folder)`` → assemblies over a unit pool.

Discovers ``*.prompt.yaml`` assemblies and units by name; ``child:``/part refs
resolve against the pool (lazy, memoized, cycle-detected). Two assemblies share the
same unit objects; each assembly hashes identical to a hand-built twin.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import CircularReference, DuplicateUnit, UnitNotFound, load

pytest.importorskip("yaml")

FIXTURES = Path(__file__).parent / "fixtures"
PKG = FIXTURES / "support.prompt"


def _hand_built_triage() -> p.Assembly:
    disclaimer = p.Unit(
        "disclaimer",
        params=("region",),
        sections=(p.Static("disclaimer", p.Text("Disclaimer for {{region}}.")),),
    )
    system = p.Unit(
        "system",
        params=(p.Param("tier", "free"), p.Param("region")),
        sections=(
            p.Static("intro", p.Text("You are support for the {{tier}} tier.")),
            p.Child("disc", disclaimer, bind={"region": "{{region}}"}),
        ),
    )
    user = p.Unit(
        "user",
        params=("question",),
        sections=(p.Static("user", p.Text("User asks: {{question}}")),),
    )
    return p.Assembly(
        "triage",
        (
            p.MessageSpec("system", system, {"tier": "{{tier}}", "region": "{{region}}"}),
            p.MessageSpec("user", user, {"question": "{{question}}"}),
        ),
    )


def test_discovery() -> None:
    pkg = load(PKG)
    assert pkg.assemblies() == ["escalation", "triage"]
    assert pkg.units() == ["disclaimer", "system", "user"]


def test_triage_assembly_matches_hand_built() -> None:
    triage = load(PKG)["triage"]
    built = _hand_built_triage()
    assert triage.full_version() == built.full_version()
    inputs = {"tier": "free", "region": "EU", "question": "help?"}
    assert triage.resolve(inputs).structure_hash == built.resolve(inputs).structure_hash
    assert triage.resolve(inputs).instance_hash == built.resolve(inputs).instance_hash


def test_assemblies_share_units_but_are_distinct() -> None:
    pkg = load(PKG)
    triage, escalation = pkg["triage"], pkg["escalation"]
    # same underlying unit object for the shared "system" and "user" units
    assert triage.messages[0].unit is escalation.messages[0].unit
    assert triage.messages[1].unit is escalation.messages[1].unit
    # but distinct assemblies (escalation pins tier="pro" via its bind)
    assert triage.full_version() != escalation.full_version()


def test_child_resolves_and_renders() -> None:
    triage = load(PKG)["triage"]
    messages = triage.resolve({"tier": "free", "region": "EU", "question": "hi?"}).materialize()
    system_text = "".join(part.text for part in messages[0].parts if isinstance(part, p.Text))
    assert "support for the free tier" in system_text
    assert "Disclaimer for EU." in system_text  # the child unit rendered inline


def test_unit_not_found(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "bad.prompt"
    pkg_dir.mkdir()
    (pkg_dir / "a.prompt.yaml").write_text(
        "parts:\n  - name: system\n    unit: nope\n    bind: {}\n"
    )
    with pytest.raises(UnitNotFound):
        load(pkg_dir)["a"]


def test_duplicate_unit_name(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "dup.prompt"
    pkg_dir.mkdir()
    (pkg_dir / "foo.md").write_text("hi")
    (pkg_dir / "foo").mkdir()
    (pkg_dir / "foo" / "index.md").write_text("hi")
    with pytest.raises(DuplicateUnit):
        load(pkg_dir)


def test_circular_child_reference(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "cyc.prompt"
    (pkg_dir / "a").mkdir(parents=True)
    (pkg_dir / "b").mkdir()
    (pkg_dir / "a" / "unit.yaml").write_text(
        "sections:\n  - name: s\n    child:\n      unit: b\n      bind: {}\n"
    )
    (pkg_dir / "b" / "unit.yaml").write_text(
        "sections:\n  - name: s\n    child:\n      unit: a\n      bind: {}\n"
    )
    with pytest.raises(CircularReference):
        load(pkg_dir).unit("a")


def test_load_non_folder_errors(tmp_path: Path) -> None:
    from peisinoe_tools.storage import StorageError

    f = tmp_path / "x.prompt"
    f.write_text("not a folder")
    with pytest.raises(StorageError):
        load(f)
