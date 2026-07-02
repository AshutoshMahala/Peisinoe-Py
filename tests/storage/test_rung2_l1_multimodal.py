"""Rung 2 — L1 multimodal: markdown ``![](path)`` embeds → ``Blob``.

One content file compiles to one ``Static`` of interleaved ``Text``/``Blob`` parts
in document order; ``Blob`` identity (media_type + fingerprint) is fully hashed, so
``loaded.sha == built.sha`` covers it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import FileMissing, PathEscape, load_unit
from peisinoe_tools.storage.markdown import media_type_for
from tests.storage._harness import assert_same_unit

FIXTURES = Path(__file__).parent / "fixtures"


def test_embed_becomes_blob_with_ordered_parts() -> None:
    loaded = load_unit(FIXTURES / "onboarding.md")
    banner = (FIXTURES / "assets" / "banner.png").read_bytes()
    built = p.Unit(
        "onboarding",
        sections=(
            p.Static(
                "onboarding",
                p.Text("You are an onboarding assistant. Greet the user.\n\n"),
                p.Blob("image/png", banner),
                p.Text("\n\nKeep replies under three sentences."),
            ),
        ),
    )
    assert_same_unit(loaded, built, {})


def test_materialized_parts_are_text_blob_text() -> None:
    parts = load_unit(FIXTURES / "onboarding.md").resolve({}).materialize()[0].parts
    assert [type(part).__name__ for part in parts] == ["Text", "Blob", "Text"]
    blob = parts[1]
    assert isinstance(blob, p.Blob)
    assert blob.media_type == "image/png"


def test_media_type_from_extension_is_deterministic() -> None:
    assert media_type_for(".PNG") == "image/png"
    assert media_type_for(".mp3") == "audio/mpeg"
    assert media_type_for(".xyz") == "application/octet-stream"


def test_inline_embed_preserves_surrounding_spaces(tmp_path: Path) -> None:
    (tmp_path / "i.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "u.md").write_text("See ![icon](i.png) here.")
    parts = load_unit(tmp_path / "u.md").resolve({}).materialize()[0].parts
    assert isinstance(parts[0], p.Text) and parts[0].text == "See "
    assert isinstance(parts[2], p.Text) and parts[2].text == " here."


def test_missing_embed_file_errors(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("![x](nope.png)")
    with pytest.raises(FileMissing):
        load_unit(tmp_path / "u.md")


def test_embed_escaping_bundle_root_is_refused(tmp_path: Path) -> None:
    (tmp_path / "secret.png").write_bytes(b"x")
    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "u.md").write_text("![x](../secret.png)")
    with pytest.raises(PathEscape):
        load_unit(sub / "u.md")
