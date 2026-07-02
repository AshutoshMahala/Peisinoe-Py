"""Rung 1 — L1: a bare ``.md`` file is a unit.

Governing proof: the loaded unit is identity-identical to the hand-built one
(``loaded.sha == built.sha``).
"""

from __future__ import annotations

from pathlib import Path

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from tests.storage._harness import assert_same_unit

FIXTURES = Path(__file__).parent / "fixtures"


def test_bare_md_is_a_unit() -> None:
    loaded = load_unit(FIXTURES / "greeting.md")
    built = p.Unit(
        "greeting",
        params=("name",),
        sections=(p.Static("greeting", p.Text("Hello {{name}}.")),),
    )
    assert_same_unit(loaded, built, {"name": "Ada"})


def test_bare_md_materializes() -> None:
    loaded = load_unit(FIXTURES / "greeting.md")
    assert loaded.resolve({"name": "Ada"}).materialize_text() == "Hello Ada."


def test_name_is_file_stem_and_param_inferred() -> None:
    loaded = load_unit(FIXTURES / "greeting.md")
    assert loaded.name == "greeting"
    assert loaded.required_inputs() == ["name"]
