"""Schema strictness — unknown keys are errors EVERYWHERE (reference: the
`docs/reference/storage-schema.md` opening claim, verified here).

Silent key acceptance is the rename-drift failure mode: a typo'd field quietly
does nothing. Every mapping in the format rejects keys outside its exact set.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import ContentError, ManifestError

pytest.importorskip("yaml")


def _unit(tmp_path: Path, yaml: str) -> object:
    u = tmp_path / "u"
    u.mkdir()
    (u / "unit.yaml").write_text(yaml)
    return load_unit(u)


def test_param_detail_unknown_key_rejected(tmp_path: Path) -> None:
    with pytest.raises(ManifestError) as exc:
        _unit(tmp_path, "params:\n  x:\n    typo: oops\nsections:\n  - name: s\n    text: hi\n")
    assert "typo" in str(exc.value)


def test_param_sensitive_must_be_bool(tmp_path: Path) -> None:
    # bool('false') is True — the exact silent inversion this guards against
    with pytest.raises(ManifestError) as exc:
        _unit(
            tmp_path,
            'params:\n  x:\n    sensitive: "false"\nsections:\n  - name: s\n    text: hi\n',
        )
    assert "sensitive" in str(exc.value)


@pytest.mark.parametrize(
    ("label", "section"),
    [
        ("text", "  - name: s\n    text: hi\n    stray: x\n"),
        ("input", "  - name: s\n    input: img\n    stray: x\n"),
        ("blob-section", "  - name: s\n    blob:\n      file: a.png\n    stray: x\n"),
        ("ref-section",
         "  - name: s\n    ref:\n      media_type: image/png\n      uri: s3://b/x\n    stray: x\n"),
        ("unit-ref", "  - name: s\n    unit: other\n    stray: x\n"),
        ("include", "  - name: s\n    include: a.md\n    stray: x\n"),
        ("select",
         "  - name: s\n    type: Select\n    on: t\n    cases:\n      a: a.md\n    stray: x\n"),
        ("arrange",
         "  - name: s\n    type: Arrange\n    on: t\n    items:\n      a: a.md\n    stray: x\n"),
    ],
)
def test_every_section_form_rejects_unknown_keys(
    tmp_path: Path, label: str, section: str
) -> None:
    (tmp_path / "u").mkdir()
    (tmp_path / "u" / "a.md").write_text("hi")
    (tmp_path / "u" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    (tmp_path / "u" / "unit.yaml").write_text(
        f"params:\n  img:\n    type: blob\n  t:\nsections:\n{section}"
    )
    with pytest.raises(ManifestError) as exc:
        load_unit(tmp_path / "u")
    assert "stray" in str(exc.value), label


def test_mixed_form_keys_rejected(tmp_path: Path) -> None:
    # a unit-reference section with an unrelated `text:` must not silently
    # ignore the text — the exact ambiguity the per-form key sets close
    with pytest.raises(ManifestError) as exc:
        _unit(tmp_path, "sections:\n  - name: s\n    unit: other\n    text: ignored\n")
    assert "text" in str(exc.value)


def test_blob_mapping_unknown_key_rejected(tmp_path: Path) -> None:
    (tmp_path / "u").mkdir()
    (tmp_path / "u" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    (tmp_path / "u" / "unit.yaml").write_text(
        "sections:\n  - name: s\n    blob:\n      file: a.png\n      typo: x\n"
    )
    with pytest.raises(ContentError):
        load_unit(tmp_path / "u")


def test_ref_mapping_unknown_key_rejected(tmp_path: Path) -> None:
    with pytest.raises(ContentError):
        _unit(
            tmp_path,
            "sections:\n  - name: s\n    ref:\n      media_type: image/png\n"
            "      uri: s3://b/x\n      typo: x\n",
        )


@pytest.mark.parametrize("bad", ["9f2c8e", "G" * 64, "9F2C8E" + "0" * 58])
def test_ref_fingerprint_must_be_64_lowercase_hex(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ContentError) as exc:
        _unit(
            tmp_path,
            "sections:\n  - name: s\n    ref:\n      media_type: image/png\n"
            f"      uri: s3://b/x\n      fingerprint: \"{bad}\"\n",
        )
    assert "64 lowercase hex" in str(exc.value)


def test_valid_fingerprint_accepted(tmp_path: Path) -> None:
    _unit(
        tmp_path,
        "sections:\n  - name: s\n    ref:\n      media_type: image/png\n"
        f"      uri: s3://b/x\n      fingerprint: \"{'a' * 64}\"\n",
    )


# -- falsy is not "absent": only YAML null means empty -------------------------


@pytest.mark.parametrize("falsy", ["false", "0", '""', "[]"])
def test_falsy_params_container_rejected(tmp_path: Path, falsy: str) -> None:
    with pytest.raises(ManifestError):
        _unit(tmp_path, f"params: {falsy}\nsections:\n  - name: s\n    text: hi\n")


@pytest.mark.parametrize("falsy", ["false", "0", '""', "[]"])
def test_falsy_param_detail_rejected(tmp_path: Path, falsy: str) -> None:
    with pytest.raises(ManifestError):
        _unit(tmp_path, f"params:\n  x: {falsy}\nsections:\n  - name: s\n    text: hi\n")


def test_null_params_and_null_detail_are_empty(tmp_path: Path) -> None:
    # explicit YAML null is the documented shorthand for "empty"
    unit = _unit(tmp_path, "params:\nsections:\n  - name: s\n    text: hi\n")
    assert unit.params == ()  # type: ignore[attr-defined]
    (tmp_path / "b").mkdir()
    unit2 = _unit(
        tmp_path / "b",
        "params:\n  x:\nsections:\n  - name: s\n    text: '{{x}}'\n",
    )
    assert [pa.name for pa in unit2.params] == ["x"]  # type: ignore[attr-defined]


@pytest.mark.parametrize("falsy", ["false", "0", '""', "[]"])
def test_falsy_assembly_params_and_imports_rejected(tmp_path: Path, falsy: str) -> None:
    from peisinoe_tools.storage import load

    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("hi")
    (pkg / "a.assembly.yaml").write_text(
        f"params: {falsy}\nparts:\n  - name: s\n    unit: u\n"
    )
    with pytest.raises(ManifestError):
        load(pkg)["a"]

    pkg2 = tmp_path / "q.prompt"
    pkg2.mkdir()
    (pkg2 / "u.md").write_text("hi")
    (pkg2 / "index.yaml").write_text(f"imports: {falsy}\n")
    with pytest.raises(ManifestError):
        load(pkg2)


# -- paths only go down ---------------------------------------------------------


def test_dotdot_rejected_even_when_non_escaping(tmp_path: Path) -> None:
    from peisinoe_tools.storage.errors import PathEscape

    u = tmp_path / "u"
    (u / "sub").mkdir(parents=True)
    (u / "a.md").write_text("hi")
    (u / "unit.yaml").write_text("sections:\n  - name: s\n    include: sub/../a.md\n")
    with pytest.raises(PathEscape) as exc:
        load_unit(u)
    assert "only go down" in str(exc.value)
