"""Rung 6 — L3 branches: ``type: Select`` / ``type: Arrange``.

Branch identity (name/on/default/case-keys/child shas) is fully hashed, so the sha
spine covers it; the added proof is that the *reachable variant space* matches
(``enumerate_reachable``). Case/item keys become the built section names (§18.4).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import ManifestError, SectionKindError
from tests.storage._harness import assert_same_unit

pytest.importorskip("yaml")

FIXTURES = Path(__file__).parent / "fixtures"
BRANCHES = FIXTURES / "l3_branches"


def _built() -> p.Unit:
    return p.Unit(
        "branchy",
        params=(p.Param("tier", "free"), p.Param("karma", "off"), p.Param("experiment", "a")),
        sections=(
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("free", p.Text("Free tier.")),
                    "pro": p.Static("pro", p.Text("Pro tier.")),
                    "team": p.Static("team", p.Text("Team tier.")),
                },
                default="free",
            ),
            p.Select(
                "karma",
                on="karma",
                cases={
                    "on": p.Select(
                        "on",
                        on="experiment",
                        cases={
                            "a": p.Static("a", p.Text("Karma on, arm A.")),
                            "b": p.Static("b", p.Text("Karma on, arm B.")),
                        },
                        default="a",
                    ),
                    "off": p.Static("off", p.Text("Karma off.")),
                },
                default="off",
            ),
        ),
    )


def test_ragged_nested_select_matches_hand_built() -> None:
    loaded = load_unit(BRANCHES)
    assert_same_unit(loaded, _built(), {"tier": "pro", "karma": "on", "experiment": "b"})


def test_reachable_variant_space_matches() -> None:
    loaded = load_unit(BRANCHES)
    loaded_variants = {c.structure_hash for c in loaded.enumerate_reachable()}
    built_variants = {c.structure_hash for c in _built().enumerate_reachable()}
    assert loaded_variants == built_variants
    assert len(loaded_variants) == 9  # tier(3) x (off | on-a | on-b)


def test_case_key_becomes_section_name() -> None:
    rules = load_unit(BRANCHES).sections[0]
    assert isinstance(rules, p.Select)
    assert rules.cases["free"].name == "free"
    # ragged: the "on" case is a nested Select named after its key; "off" is a leaf
    karma = load_unit(BRANCHES).sections[1]
    assert isinstance(karma, p.Select)
    assert isinstance(karma.cases["on"], p.Select)
    assert karma.cases["on"].name == "on"
    assert isinstance(karma.cases["off"], p.Static)


def test_ragged_resolution() -> None:
    unit = load_unit(BRANCHES)
    assert unit.resolve({"karma": "off"}).materialize_text().endswith("Karma off.")
    assert unit.resolve({"karma": "on", "experiment": "b"}).materialize_text().endswith(
        "Karma on, arm B."
    )


def test_select_tags_preserved(tmp_path: Path) -> None:
    # Select tags are NOT hashed → targeted check (assertion #2).
    (tmp_path / "a.md").write_text("A")
    body = (
        "params:\n  k:\n    default: a\n"
        "sections:\n  - name: s\n    type: Select\n    on: k\n"
        "    tags: [branchy]\n    cases:\n      a: a.md\n"
    )
    (tmp_path / "unit.yaml").write_text(body)
    loaded = load_unit(tmp_path)
    assert loaded.sections[0].tags == ("branchy",)


def test_arrange_orders_by_input(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("[A]")
    (tmp_path / "b.md").write_text("[B]")
    body = (
        "params:\n  layout:\n    type: str\n"
        "sections:\n  - name: body\n    type: Arrange\n    on: layout\n"
        "    items:\n      a: a.md\n      b: b.md\n"
    )
    (tmp_path / "unit.yaml").write_text(body)
    unit = load_unit(tmp_path)
    assert unit.resolve({"layout": ("b", "a")}).materialize_text() == "[B]\n\n[A]"


def test_unquoted_bool_case_key_errors(tmp_path: Path) -> None:
    (tmp_path / "x.md").write_text("x")
    body = (
        "params:\n  k:\n    default: a\n"
        "sections:\n  - name: s\n    type: Select\n    on: k\n"
        "    cases:\n      on: x.md\n"  # `on` parses as bool True → must be quoted
    )
    (tmp_path / "unit.yaml").write_text(body)
    with pytest.raises(ManifestError):
        load_unit(tmp_path)


def test_unknown_type_errors(tmp_path: Path) -> None:
    body = "sections:\n  - name: s\n    type: Switch\n    on: k\n"
    (tmp_path / "unit.yaml").write_text(body)
    with pytest.raises(SectionKindError):
        load_unit(tmp_path)
