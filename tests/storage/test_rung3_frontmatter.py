"""Rung 3 — front-matter: ``name`` / ``tags`` / ``raw``.

``raw`` and ``name`` are hashed (caught by the sha spine); ``tags`` are **not**
hashed, so they get a *targeted* structural check here (assertion #2, §2 of the
plan). Front-matter needs a parser, so this module skips without PyYAML.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import FrontMatterError
from tests.storage._harness import assert_same_unit

pytest.importorskip("yaml")  # front-matter needs the [storage] parser

FIXTURES = Path(__file__).parent / "fixtures"


def test_name_override_and_tags() -> None:
    loaded = load_unit(FIXTURES / "greeting_tagged.md")
    built = p.Unit(
        "greeter",  # front-matter name, NOT the file stem "greeting_tagged"
        params=("name",),
        sections=(p.Static("greeter", p.Text("Hello {{name}}."), tags=("welcome", "safety")),),
    )
    assert_same_unit(loaded, built, {"name": "Ada"})
    # tags are NOT hashed → sha can't prove them; check them directly (assertion #2)
    assert loaded.sections[0].tags == ("welcome", "safety")
    assert loaded.name == "greeter"


def test_tags_do_not_affect_identity() -> None:
    # Same unit without tags has the SAME full_version — which is exactly why the
    # tag check above is needed on top of the sha spine.
    tagged = load_unit(FIXTURES / "greeting_tagged.md")
    untagged = p.Unit(
        "greeter",
        params=("name",),
        sections=(p.Static("greeter", p.Text("Hello {{name}}.")),),
    )
    assert tagged.full_version() == untagged.full_version()


def test_empty_signature_makes_file_literal() -> None:
    # `params: {}` = zero holes: substitution is scoped to the (empty) signature,
    # so {{var}} is literal content. (This replaced the retired `raw:` key.)
    loaded = load_unit(FIXTURES / "raw_example.md")
    built = p.Unit(
        "raw_example",
        sections=(p.Static("raw_example", p.Text("Use {{var}} literally.")),),
    )
    assert_same_unit(loaded, built, {})
    assert loaded.required_inputs() == []  # nothing declared, nothing inferred
    assert loaded.resolve({}).materialize_text() == "Use {{var}} literally."


def test_unclosed_front_matter_errors(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\nname: x\nHello.")
    with pytest.raises(FrontMatterError):
        load_unit(tmp_path / "u.md")


def test_unknown_key_errors(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\nrole: system\n---\nHi.")
    with pytest.raises(FrontMatterError):
        load_unit(tmp_path / "u.md")


def test_norway_tag_must_be_quoted(tmp_path: Path) -> None:
    # `tags: [on]` parses `on` as the bool True → rejected (quote it).
    (tmp_path / "u.md").write_text("---\ntags: [on]\n---\nHi.")
    with pytest.raises(FrontMatterError):
        load_unit(tmp_path / "u.md")


def test_raw_key_is_retired(tmp_path: Path) -> None:
    # `raw:` left the front-matter vocabulary — declare `params: {}` instead.
    (tmp_path / "u.md").write_text("---\nraw: true\n---\nHi.")
    with pytest.raises(FrontMatterError):
        load_unit(tmp_path / "u.md")


def test_bom_does_not_hide_front_matter(tmp_path: Path) -> None:
    # A UTF-8 BOM (common from Windows editors) must not silently disable
    # front-matter — losing `tags` would silently change eval targeting.
    (tmp_path / "u.md").write_text('﻿---\ntags: [safety]\n---\nHi.', encoding="utf-8")
    loaded = load_unit(tmp_path / "u.md")
    assert loaded.sections[0].tags == ("safety",)


def test_bom_is_stripped_from_bodies_without_front_matter(tmp_path: Path) -> None:
    # The BOM is an encoding artifact; it must not leak into content (or hashes).
    (tmp_path / "u.md").write_text("﻿Hi.", encoding="utf-8")
    loaded = load_unit(tmp_path / "u.md")
    assert loaded.resolve({}).materialize_text() == "Hi."
