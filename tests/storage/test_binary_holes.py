"""Wall 1(b) — typed standalone-line binary holes in bare ``.md`` (MultimodalInput §2).

A standalone-line ``{{token}}`` whose param is declared ``type: blob``/``ref``
compiles to an ``Input`` part; scalars stay substitution; undeclared stays
literal; inline binary is a load-time coded error. The governing invariant
extends: ``loaded.sha == hand_built.sha`` for ``Text+Input+Text`` shapes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load, load_unit
from peisinoe_tools.storage.errors import ContentError, ManifestError

pytest.importorskip("yaml")

PDF = p.Blob("application/pdf", b"%PDF-fake")


def _md(tmp_path: Path, body: str, params: str = "  brand_pdf:\n    type: ref") -> Path:
    f = tmp_path / "brief.md"
    f.write_text(f"---\nparams:\n{params}\n---\n{body}")
    return f


# -- the governing invariant: loaded == hand-built ------------------------------


def test_hole_compiles_to_hand_built_shape(tmp_path: Path) -> None:
    f = _md(tmp_path, "Follow the brand guide:\n\n{{brand_pdf}}\n\nMatch it exactly.")
    built = p.Unit(
        "brief",
        params=("brand_pdf",),
        sections=(
            p.Static(
                "brief",
                p.Text("Follow the brand guide:\n\n"),
                p.Input("brand_pdf"),
                p.Text("\nMatch it exactly."),
            ),
        ),
    )
    assert load_unit(f).full_version() == built.full_version()


def test_wall_1_closed_end_to_end(tmp_path: Path) -> None:
    # the original silent-drop, reproduced FIXED: the PDF appears in the output
    f = _md(tmp_path, "Guidelines:\n\n{{brand_pdf}}")
    [msg] = load_unit(f).resolve({"brand_pdf": PDF}).materialize()
    assert any(isinstance(x, p.Blob) and x.data == b"%PDF-fake" for x in msg.parts)


# -- the case table (§2.1) -------------------------------------------------------


def _parts(tmp_path: Path, body: str) -> list[object]:
    unit = load_unit(_md(tmp_path, body))
    [section] = unit.sections
    assert isinstance(section, p.Static)
    return list(section.parts)


def test_blank_lines_survive_verbatim(tmp_path: Path) -> None:
    parts = _parts(tmp_path, "text\n\n{{brand_pdf}}\n\ntext")
    assert [type(x).__name__ for x in parts] == ["Text", "Input", "Text"]
    assert parts[0].text == "text\n\n"  # type: ignore[union-attr]
    assert parts[2].text == "\ntext"  # type: ignore[union-attr]


def test_hole_at_start_and_end(tmp_path: Path) -> None:
    start = _parts(tmp_path, "{{brand_pdf}}\nrest")
    assert [type(x).__name__ for x in start] == ["Input", "Text"]
    end = _parts(tmp_path, "rest\n{{brand_pdf}}")
    assert [type(x).__name__ for x in end] == ["Text", "Input"]


def test_file_that_is_only_a_hole(tmp_path: Path) -> None:
    assert [type(x).__name__ for x in _parts(tmp_path, "{{brand_pdf}}")] == ["Input"]


def test_consecutive_holes_and_double_placement(tmp_path: Path) -> None:
    parts = _parts(tmp_path, "{{brand_pdf}}\n{{brand_pdf}}")
    assert [type(x).__name__ for x in parts] == ["Input", "Input"]


def test_horizontal_whitespace_and_inner_spaces(tmp_path: Path) -> None:
    for body in ("  {{brand_pdf}}  ", "\t{{brand_pdf}}", "\v{{brand_pdf}}", "{{ brand_pdf }}"):
        assert [type(x).__name__ for x in _parts(tmp_path, body)] == ["Input"], body


def test_scalar_standalone_line_stays_substitution(tmp_path: Path) -> None:
    f = _md(tmp_path, "{{style}}", params="  style:\n    default: bold")
    assert load_unit(f).resolve({}).materialize_text() == "bold"


def test_undeclared_token_stays_literal(tmp_path: Path) -> None:
    f = _md(tmp_path, "{{not_declared}}")
    assert load_unit(f).resolve({"brand_pdf": PDF}).materialize()[0].parts[0].text == (
        "{{not_declared}}"
    )  # type: ignore[union-attr]


def test_fenced_token_is_still_a_hole_documented(tmp_path: Path) -> None:
    # fences are NOT syntax-aware (stated in the plan; consistent with scalar
    # substitution today) — a declared binary token in a fence is active
    parts = _parts(tmp_path, "```\n{{brand_pdf}}\n```")
    assert [type(x).__name__ for x in parts] == ["Text", "Input", "Text"]


# -- errors -----------------------------------------------------------------------


def test_inline_binary_is_a_load_error_with_fields(tmp_path: Path) -> None:
    f = _md(tmp_path, "see {{brand_pdf}} here")
    with pytest.raises(ContentError) as exc:
        load_unit(f)
    err = exc.value
    assert "standalone line" in str(err)
    assert err.diagnostic is not None and err.diagnostic.fields["param"] == "brand_pdf"


def test_unknown_type_rejected(tmp_path: Path) -> None:
    f = _md(tmp_path, "{{brand_pdf}}", params="  brand_pdf:\n    type: reff")  # typo
    with pytest.raises(ManifestError) as exc:
        load_unit(f)
    assert "reff" in str(exc.value)


def test_params_empty_and_no_front_matter_untouched(tmp_path: Path) -> None:
    literal = tmp_path / "lit.md"
    literal.write_text("---\nparams: {}\n---\n{{anything}}")
    assert load_unit(literal).resolve({}).materialize_text() == "{{anything}}"
    bare = tmp_path / "bare.md"
    bare.write_text("Hello {{name}}.")
    assert load_unit(bare).resolve({"name": "Ada"}).materialize_text() == "Hello Ada."


# -- variadic through the loader (walls compose) -----------------------------------


def test_variadic_list_through_a_loaded_hole(tmp_path: Path) -> None:
    pkg = tmp_path / "g.prompt"
    pkg.mkdir()
    (pkg / "gallery.md").write_text(
        "---\nparams:\n  refs:\n    type: blob\n---\nGallery:\n\n{{refs}}"
    )
    unit = load(pkg).unit("gallery")
    one = unit.resolve({"refs": [PDF]})
    three = unit.resolve({"refs": [PDF, PDF, PDF]})
    assert one.structure_hash == three.structure_hash  # 1-vs-N: one variant
    assert one.instance_hash != three.instance_hash
    blobs = [x for x in three.materialize()[0].parts if isinstance(x, p.Blob)]
    assert len(blobs) == 3
