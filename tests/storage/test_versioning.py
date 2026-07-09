"""Version & addressing — the ``name@version#hash`` slice (VersionAddressing.md).

Covers the reference grammar (`parse_ref`), the ``version:`` authored key across
all three surface forms, (name, version) indexing + ambiguity, ``#hash``
verification, the Python API, imports (+ ``@version`` selection), and the
in-place-edit lifecycle. Version is unhashed and loader-owned (D2): no core object
changes. Hashes are computed, never written into files.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from peisinoe_tools.storage import (
    AmbiguousVersion,
    DuplicateUnit,
    InvalidRef,
    RefMismatch,
    UnitNotFound,
    VersionNotFound,
    load,
    parse_ref,
)
from peisinoe_tools.storage.errors import ManifestError
from peisinoe_tools.storage.refs import ParsedRef

pytest.importorskip("yaml")


# -- grammar ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("greet", ParsedRef("greet")),
        ("greet@v1", ParsedRef("greet", "v1")),
        ("greet@2", ParsedRef("greet", "2")),  # digit-leading version
        ("greet@1.2.3", ParsedRef("greet", "1.2.3")),
        ("greet#8f948fbe", ParsedRef("greet", None, "8f948fbe")),
        ("greet@v1#8f948fbe", ParsedRef("greet", "v1", "8f948fbe")),
        ("a.b-c_d", ParsedRef("a.b-c_d")),
    ],
)
def test_parse_ref_valid(text: str, expected: ParsedRef) -> None:
    assert parse_ref(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "@v1",  # empty name
        "greet@",  # empty version
        "greet#",  # empty hash
        "greet@v1@v2",  # repeated @
        "greet#aa#bb",  # repeated #
        "greet#deadbeef@v1",  # # before @
        "greet#XYZ",  # non-hex
        "greet#dead",  # hash < 8 chars
        "greet#DEADBEEF",  # uppercase hex
        "1greet",  # name may not start with a digit
        "gr eet",  # space
    ],
)
def test_parse_ref_invalid(text: str) -> None:
    with pytest.raises(InvalidRef):
        parse_ref(text)


# -- authored key: coercion ---------------------------------------------------


def _unit_file(pkg: Path, stem: str, front: str, body: str = "hi") -> None:
    (pkg / f"{stem}.md").write_text(f"---\n{front}\n---\n{body}")


def test_version_int_coerces_to_string(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_2", "name: greet\nversion: 2")  # YAML int
    assert load(pkg).versions("greet") == ("2",)


@pytest.mark.parametrize("bad", ["version: 1.2", "version: on"])
def test_version_float_or_bool_rejected(tmp_path: Path, bad: str) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_x", f"name: greet\n{bad}")
    with pytest.raises(ManifestError):
        load(pkg)


def test_malformed_front_matter_raises_at_load_not_access(tmp_path: Path) -> None:
    # The (name, version) index needs a metadata scan at load(), so a broken
    # file surfaces immediately — NOT on first unit access. Deliberate timing
    # change (VersionAddressing §3.5); this test pins the scan's eagerness.
    from peisinoe_tools.storage.errors import FrontMatterError

    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    (pkg / "ok.md").write_text("fine")
    (pkg / "broken.md").write_text("---\n{bad: [\n---\nHi.")
    with pytest.raises(FrontMatterError):
        load(pkg)  # no unit access — load() itself must raise


def test_version_declared_needs_explicit_name(tmp_path: Path) -> None:
    # D5: a version without a name would let the filename stem leak into the hash.
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "version: v1")  # no name:
    with pytest.raises(ManifestError):
        load(pkg)


# -- coexistence & the unhashed proof -----------------------------------------


def test_versioned_siblings_coexist_and_are_unhashed(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1", body="Same body.")
    _unit_file(pkg, "greet_v2", "name: greet\nversion: v2", body="Same body.")
    loaded = load(pkg)
    assert loaded.versions("greet") == ("v1", "v2")
    v1, v2 = loaded.unit("greet@v1"), loaded.unit("greet@v2")
    # identical bodies + same declared name => identical identity: version is unhashed
    assert v1.full_version() == v2.full_version()


def test_versioned_siblings_differ_when_bodies_differ(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1", body="One.")
    _unit_file(pkg, "greet_v2", "name: greet\nversion: v2", body="Two.")
    loaded = load(pkg)
    assert loaded.unit("greet@v1").full_version() != loaded.unit("greet@v2").full_version()


def test_duplicate_name_version_rejected(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "a", "name: greet\nversion: v1")
    _unit_file(pkg, "b", "name: greet\nversion: v1")  # same (name, version)
    with pytest.raises(DuplicateUnit):
        load(pkg)


def test_all_three_surface_forms_versioned(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    # L1 bare .md
    _unit_file(pkg, "l1_v1", "name: doc\nversion: v1", body="L1")
    # L2 index.md folder
    (pkg / "l2_v2").mkdir()
    (pkg / "l2_v2" / "index.md").write_text("---\nname: doc\nversion: v2\n---\nL2")
    # L3 unit.yaml folder
    (pkg / "l3_v3").mkdir()
    (pkg / "l3_v3" / "unit.yaml").write_text(
        "name: doc\nversion: v3\nsections:\n  - name: s\n    text: L3\n"
    )
    loaded = load(pkg)
    assert loaded.versions("doc") == ("v1", "v2", "v3")
    assert loaded.unit("doc@v1").resolve({}).materialize_text() == "L1"
    assert loaded.unit("doc@v2").resolve({}).materialize_text() == "L2"
    assert loaded.unit("doc@v3").resolve({}).materialize_text() == "L3"


def test_l3_duplicated_asset_fingerprints_identically(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    png = b"\x89PNG\r\n\x1a\n" + b"identical-bytes"
    for ver in ("v1", "v2"):
        folder = pkg / f"guide_{ver}"
        folder.mkdir()
        (folder / "logo.png").write_bytes(png)  # duplicated across versions
        (folder / "unit.yaml").write_text(
            f"name: guide\nversion: {ver}\n"
            "sections:\n  - name: body\n    blob:\n      file: logo.png\n"
        )
    loaded = load(pkg)
    # self-contained folders, identical bytes -> identical identity
    assert loaded.unit("guide@v1").full_version() == loaded.unit("guide@v2").full_version()


# -- ambiguity ----------------------------------------------------------------


def test_bare_lookup_ambiguous_with_multiple_versions(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1")
    _unit_file(pkg, "greet_v2", "name: greet\nversion: v2")
    loaded = load(pkg)
    with pytest.raises(AmbiguousVersion) as exc:
        loaded.unit("greet")
    assert "v1" in str(exc.value) and "v2" in str(exc.value)


def test_single_version_works_bare_and_addressed(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1", body="Hello.")
    loaded = load(pkg)
    assert loaded.unit("greet").full_version() == loaded.unit("greet@v1").full_version()


def test_unknown_version_lists_available(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1")
    loaded = load(pkg)
    with pytest.raises(VersionNotFound) as exc:
        loaded.unit("greet@v9")
    assert "v1" in str(exc.value)


def test_unversioned_package_unchanged(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet", "", body="Hi.")  # no front-matter version at all
    loaded = load(pkg)
    assert loaded.unit("greet").resolve({}).materialize_text() == "Hi."
    assert loaded.versions("greet") == (None,)


# -- verification (#hash) -----------------------------------------------------


def _one_versioned(tmp_path: Path, body: str = "Hello.") -> tuple[Path, str]:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1", body=body)
    sha = load(pkg).unit("greet@v1").full_version()
    return pkg, sha


def test_hash_full_and_prefix_pass(tmp_path: Path) -> None:
    pkg, sha = _one_versioned(tmp_path)
    loaded = load(pkg)
    assert loaded.unit(f"greet@v1#{sha}") is not None  # full digest
    assert loaded.unit(f"greet@v1#{sha[:8]}") is not None  # 8-char prefix
    assert loaded.unit("greet", sha=sha[:8]) is not None  # via kwarg


def test_hash_wrong_prefix_fails(tmp_path: Path) -> None:
    pkg, _ = _one_versioned(tmp_path)
    loaded = load(pkg)
    with pytest.raises(RefMismatch):
        loaded.unit("greet@v1#00000000")


def test_version_verify_wrong_content_fails(tmp_path: Path) -> None:
    # @v1#<hash-of-v2>: the human name resolves, the content assertion fails.
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1", body="One.")
    _unit_file(pkg, "greet_v2", "name: greet\nversion: v2", body="Two.")
    loaded = load(pkg)
    v2_sha = loaded.unit("greet@v2").full_version()
    with pytest.raises(RefMismatch):
        loaded.unit(f"greet@v1#{v2_sha}")


# -- API ----------------------------------------------------------------------


def test_kwargs_equivalent_to_microsyntax(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1")
    _unit_file(pkg, "greet_v2", "name: greet\nversion: v2")
    loaded = load(pkg)
    by_ref = loaded.unit("greet@v1").full_version()
    by_kwarg = loaded.unit("greet", version="v1").full_version()
    assert by_ref == by_kwarg


def test_mixing_ref_and_kwarg_rejected(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet_v1", "name: greet\nversion: v1")
    loaded = load(pkg)
    with pytest.raises(InvalidRef):
        loaded.unit("greet@v1", version="v2")


def test_versioned_assembly_addressable(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "u", "", body="body")
    for ver in ("v1", "v2"):
        (pkg / f"edit_{ver}.assembly.yaml").write_text(
            f"name: edit\nversion: {ver}\nparts:\n  - name: p\n    unit: u\n"
        )
    loaded = load(pkg)
    assert loaded.versions("edit") == ("v1", "v2")
    assert loaded["edit@v1"] is not None
    with pytest.raises(AmbiguousVersion):
        _ = loaded["edit"]


# -- imports: @version selection, no written hashes ---------------------------


def _lib_with_two_versions(root: Path) -> Path:
    lib = root / "_lib.prompt"
    lib.mkdir()
    (lib / "disc_v1.md").write_text("---\nname: disc\nversion: v1\n---\nDisc one.")
    (lib / "disc_v2.md").write_text("---\nname: disc\nversion: v2\n---\nDisc two.")
    return lib


def test_import_selects_source_version_via_at(tmp_path: Path) -> None:
    _lib_with_two_versions(tmp_path)
    app = tmp_path / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        "imports:\n  D:\n    from: ../_lib.prompt\n    unit: disc@v2\n"
    )
    (app / "main.assembly.yaml").write_text("parts:\n  - name: s\n    unit: D\n")
    assert load(app).unit("D").resolve({}).materialize_text() == "Disc two."


def test_import_without_version_is_ambiguous(tmp_path: Path) -> None:
    # the source unit has two versions; an unversioned import must not guess
    _lib_with_two_versions(tmp_path)
    app = tmp_path / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        "imports:\n  D:\n    from: ../_lib.prompt\n    unit: disc\n"
    )
    with pytest.raises(AmbiguousVersion):
        load(app).unit("D")


def test_import_hash_in_unit_field_rejected(tmp_path: Path) -> None:
    # hashes are never written to files; a caller verifies with #hash at load time
    _lib_with_two_versions(tmp_path)
    app = tmp_path / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        "imports:\n  D:\n    from: ../_lib.prompt\n    unit: disc#deadbeef\n"
    )
    with pytest.raises(ManifestError) as exc:
        load(app)
    assert "never written" in str(exc.value)


def test_imported_unit_verifiable_at_call_site(tmp_path: Path) -> None:
    # the call-site #hash form: the content assertion lives in the call, not a file
    lib = _lib_with_two_versions(tmp_path)
    sha = load(lib).unit("disc@v2").full_version()
    app = tmp_path / "app.prompt"
    app.mkdir()
    (app / "index.yaml").write_text(
        "imports:\n  D:\n    from: ../_lib.prompt\n    unit: disc@v2\n"
    )
    loaded = load(app)
    assert loaded.unit(f"D#{sha[:8]}") is not None  # verifies
    with pytest.raises(RefMismatch):
        loaded.unit("D#0000000000000000")  # drifted expectation trips


# -- lifecycle: in-place edit under a stable version --------------------------


def test_in_place_edit_drifts_bare_and_trips_hash_check(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    f = pkg / "greet_v1.md"
    f.write_text("---\nname: greet\nversion: v1\n---\nOriginal.")
    old_sha = load(pkg).unit("greet@v1").full_version()

    f.write_text("---\nname: greet\nversion: v1\n---\nEdited.")  # in-place edit
    reloaded = load(pkg)
    # bare @v1 silently follows the label to the new content (a moved git tag)
    assert reloaded.unit("greet@v1").resolve({}).materialize_text() == "Edited."
    # a call-site #hash of the old content catches the drift
    with pytest.raises(RefMismatch):
        reloaded.unit(f"greet@v1#{old_sha}")


def test_versions_unknown_name_raises(tmp_path: Path) -> None:
    pkg = tmp_path / "p.prompt"
    pkg.mkdir()
    _unit_file(pkg, "greet", "", body="hi")
    with pytest.raises(UnitNotFound):
        load(pkg).versions("nope")
