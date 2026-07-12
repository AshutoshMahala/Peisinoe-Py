"""Rung 5 — L3: ``unit.yaml`` with params + leaf sections.

sha spine covers name/joiner/params-defaults/text/raw/media_type/fingerprint. The
two non-hashed-but-functional fields get targeted checks: ``Param.sensitive`` and
``Ref.uri`` (assertion #2, §2 of the plan).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import (
    ContentError,
    FileMissing,
    ManifestError,
    SectionKindError,
)
from tests.storage._harness import assert_same_unit

pytest.importorskip("yaml")  # unit.yaml needs the [storage] parser

FP = "9f2c8e" + "0" * 58

FIXTURES = Path(__file__).parent / "fixtures"
L3 = FIXTURES / "l3_leaves"


def _param(unit: p.Unit, name: str) -> p.Param:
    return next(param for param in unit.params if param.name == name)


def test_l3_leaves_unit_matches_hand_built() -> None:
    loaded = load_unit(L3)
    logo = (L3 / "logo.png").read_bytes()
    built = p.Unit(
        "sample",
        params=(p.Param("tier", "free"), p.Param("photo", sensitive=True)),
        sections=(
            p.Static("base", p.Text("Base rules for {{tier}}."), tags=("rules",)),
            p.Static("closing", p.Text("If unclear, ask."), tags=("closing",)),
            p.Static("logo", p.Blob("image/png", logo)),
            p.Static("policy", p.Ref("application/pdf", "s3://acme/policy.pdf", FP)),
            p.Static("shot", p.Input("photo")),
        ),
    )
    assert_same_unit(loaded, built, {"photo": p.Blob("image/png", b"x")})


def test_sensitive_flag_preserved() -> None:
    # `sensitive` is not hashed → sha can't prove it; check the Param directly.
    loaded = load_unit(L3)
    assert _param(loaded, "photo").sensitive is True
    assert _param(loaded, "tier").sensitive is False


def test_ref_uri_preserved() -> None:
    # `Ref.uri` is not hashed (transport only) → check it directly.
    policy = load_unit(L3).sections[3].parts[0]
    assert isinstance(policy, p.Ref)
    assert policy.uri == "s3://acme/policy.pdf"
    assert policy.media_type == "application/pdf"
    assert policy.fingerprint == FP


def test_default_coerced_to_str() -> None:
    assert _param(load_unit(L3), "tier").default == "free"


def test_blob_media_type_inferred_when_omitted(tmp_path: Path) -> None:
    (tmp_path / "logo.png").write_bytes(b"x")
    (tmp_path / "unit.yaml").write_text("sections:\n  - name: s\n    blob:\n      file: logo.png\n")
    loaded = load_unit(tmp_path)
    blob = loaded.sections[0].parts[0]
    assert isinstance(blob, p.Blob) and blob.media_type == "image/png"
    assert loaded.name == tmp_path.name  # name defaults to the folder name


def _bad(tmp_path: Path, body: str) -> Path:
    (tmp_path / "unit.yaml").write_text(body)
    return tmp_path


def test_unknown_top_key_errors(tmp_path: Path) -> None:
    with pytest.raises(ManifestError):
        load_unit(_bad(tmp_path, "assemblies: {}\nsections:\n  - name: s\n    text: hi\n"))


def test_section_with_two_kinds_errors(tmp_path: Path) -> None:
    with pytest.raises(SectionKindError):
        load_unit(_bad(tmp_path, "sections:\n  - name: s\n    text: hi\n    input: x\n"))


def test_unit_ref_needs_a_package_context(tmp_path: Path) -> None:
    # A flat `unit:` reference resolves by name → needs load(package), not bare load_unit.
    body = "sections:\n  - name: s\n    unit: other\n"
    with pytest.raises(ManifestError):
        load_unit(_bad(tmp_path, body))


def test_nested_child_is_rejected_with_guidance(tmp_path: Path) -> None:
    # The nested `child:` is retired; the loader points to the flat `unit:` form.
    body = "sections:\n  - name: s\n    child:\n      unit: other\n"
    with pytest.raises(SectionKindError):
        load_unit(_bad(tmp_path, body))


def test_binary_param_default_errors(tmp_path: Path) -> None:
    body = (
        "params:\n  photo:\n    type: blob\n    default: x\n"
        "sections:\n  - name: s\n    input: photo\n"
    )
    with pytest.raises(ManifestError):
        load_unit(_bad(tmp_path, body))


def test_missing_include_file_errors(tmp_path: Path) -> None:
    with pytest.raises(FileMissing):
        load_unit(_bad(tmp_path, "sections:\n  - name: s\n    include: nope.md\n"))


def test_include_yaml_tags_forbidden(tmp_path: Path) -> None:
    (tmp_path / "x.md").write_text("hi")
    body = "sections:\n  - name: s\n    include: x.md\n    tags: [nope]\n"
    with pytest.raises(ManifestError):
        load_unit(_bad(tmp_path, body))


def test_ref_without_media_type_errors(tmp_path: Path) -> None:
    with pytest.raises(ContentError):
        load_unit(_bad(tmp_path, 'sections:\n  - name: s\n    ref:\n      uri: "s3://x"\n'))
