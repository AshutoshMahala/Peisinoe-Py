"""Compile a ``unit.yaml`` manifest (L3) into a ``Unit``.

Signature (``name``/``joiner``/``params``) + sections: leaf
(``include``/``text``/``blob``/``ref``/``input``), branches (``type: Select``/
``Arrange``), and ``child`` (resolved by name against a package via ``resolve_ref``).
Section names are explicit and hashed (§14); ``include`` tags come from the *file's*
front-matter, inline kinds carry their tags in yaml (§18.3).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from peisinoe_core import (
    Arrange,
    Blob,
    Child,
    Input,
    Ref,
    Section,
    Select,
    Static,
    Text,
    Unit,
    Value,
)

from .coerce import as_str_list, build_markers, build_params, check_name, require_str
from .errors import ContentError, FileMissing, ManifestError, SectionKindError
from .frontmatter import FrontMatter, parse_front_matter, split_front_matter
from .markdown import media_type_for, read_parts
from .parse import Parser, parse_file, read_text_file
from .paths import safe_join

#: Resolve a unit *name* to a built ``Unit`` (a package supplies this for ``child:``).
UnitResolver = Callable[[str], Unit]

# ``version`` is read by the package index for addressing (VersionAddressing §3.1),
# accepted-and-ignored here — it is unhashed and never rides on the ``Unit`` (§D2).
_TOP_KEYS = {"name", "joiner", "params", "sections", "markers", "version"}
_LEAF_KINDS = ("include", "text", "blob", "ref", "input")
#: Exact key set per section form — unknown keys are errors everywhere.
_SECTION_KEYS: dict[str, set[str]] = {
    "unit": {"name", "tags", "unit", "bind"},
    "include": {"name", "include"},  # tags come from the file's front-matter
    "text": {"name", "tags", "text", "raw"},
    "blob": {"name", "tags", "blob"},
    "ref": {"name", "tags", "ref"},
    "input": {"name", "tags", "input"},
    "Select": {"name", "tags", "type", "on", "cases", "default"},
    "Arrange": {"name", "tags", "type", "on", "items"},
}
_FINGERPRINT_RE = re.compile(r"[0-9a-f]{64}\Z")


def _check_section_keys(spec: dict[object, object], form: str, name: str) -> None:
    """Reject keys outside the form's exact set (YAML's bare ``on`` -> True)."""
    keys = {"on" if k is True else str(k) for k in spec}
    unknown = keys - _SECTION_KEYS[form]
    if unknown:
        raise ManifestError(
            f"section {name!r}: unknown key(s) {sorted(unknown)} for a "
            f"{form!r} section — allowed: {sorted(_SECTION_KEYS[form])}"
        )


def load_manifest_unit(
    folder: Path, parse: Parser | None, resolve_ref: UnitResolver | None = None
) -> Unit:
    """Load ``folder/unit.yaml`` into a ``Unit``. ``resolve_ref`` resolves ``child:``."""
    manifest = folder / "unit.yaml"
    data = parse_file(parse, manifest)
    if not isinstance(data, dict):
        raise ManifestError("unit.yaml must be a mapping", path=str(manifest))
    unknown = set(map(str, data)) - _TOP_KEYS
    if unknown:
        raise ManifestError(f"unknown unit.yaml key(s): {sorted(unknown)}", path=str(manifest))
    raw_name = data.get("name")
    name = require_str(raw_name, "unit.yaml 'name'") if raw_name is not None else folder.name
    check_name(name, "unit name")
    raw_joiner = data.get("joiner")
    joiner = require_str(raw_joiner, "unit.yaml 'joiner'") if raw_joiner is not None else "\n\n"
    raw_params = data.get("params")
    params, _ = build_params({} if raw_params is None else raw_params)
    raw_markers = data.get("markers")
    markers = build_markers(raw_markers, "unit.yaml") if raw_markers is not None else None
    sections = _build_sections(data.get("sections"), folder, parse, resolve_ref)
    return Unit(name, params=params, sections=sections, joiner=joiner, markers=markers)


def build_bind(spec: object, who: str) -> dict[str, Value]:
    """A ``bind`` mapping (param → ``{{placeholder}}`` or literal scalar)."""
    if not isinstance(spec, dict):
        raise ManifestError(f"{who} 'bind' must be a mapping")
    out: dict[str, Value] = {}
    for raw_key, raw_val in spec.items():
        key = require_str(raw_key, f"{who} bind key")
        out[key] = require_str(raw_val, f"{who} bind {key!r}")
    return out


def _build_sections(
    spec: object, folder: Path, parse: Parser | None, resolve_ref: UnitResolver | None
) -> tuple[Section, ...]:
    if not isinstance(spec, list) or not spec:
        raise ManifestError("unit.yaml 'sections' must be a non-empty list")
    return tuple(_build_section(item, folder, parse, resolve_ref) for item in spec)


def _build_section(
    spec: object, folder: Path, parse: Parser | None, resolve_ref: UnitResolver | None
) -> Section:
    if not isinstance(spec, dict):
        raise ManifestError("each section must be a mapping")
    name = require_str(spec.get("name"), "section 'name'")
    if not name:
        raise ManifestError("section 'name' must be non-empty")
    if "child" in spec:
        raise SectionKindError(
            f"section {name!r}: reference a unit with 'unit:' + 'bind:', not the nested 'child:'"
        )
    if "unit" in spec:
        _check_section_keys(spec, "unit", name)
        return _unit_section(name, spec, resolve_ref)
    if "type" in spec:
        return _branch_section(name, spec, folder, parse, resolve_ref)
    kinds = [kind for kind in _LEAF_KINDS if kind in spec]
    if len(kinds) != 1:
        raise SectionKindError(
            f"section {name!r} needs one of {list(_LEAF_KINDS)}, 'unit', or a 'type'; found {kinds}"
        )
    kind = kinds[0]
    if kind == "include":
        return _include_section(name, spec, folder, parse)
    _check_section_keys(spec, kind, name)
    tags = as_str_list(spec.get("tags", []), f"section {name!r} 'tags'")
    if kind == "text":
        text = require_str(spec["text"], f"section {name!r} 'text'")
        return Static(name, Text(text, raw=_raw_flag(spec, name)), tags=tags)
    if kind == "blob":
        return Static(name, _blob(spec["blob"], folder, name), tags=tags)
    if kind == "ref":
        return Static(name, _ref(spec["ref"], name), tags=tags)
    return Static(name, Input(require_str(spec["input"], f"section {name!r} 'input'")), tags=tags)


def _unit_section(
    name: str, spec: dict[object, object], resolve_ref: UnitResolver | None
) -> Child:
    """A flat unit reference: ``unit: X`` (+ optional ``bind:``) → a core ``Child``."""
    if resolve_ref is None:
        raise ManifestError(
            f"section {name!r}: a 'unit:' reference resolves by name, which needs a package "
            f"context — use load(folder), not load_unit on a bare path"
        )
    uref = require_str(spec["unit"], f"section {name!r} 'unit'")
    tags = as_str_list(spec.get("tags", []), f"section {name!r} 'tags'")
    bind = build_bind(spec.get("bind", {}), f"unit ref {name!r}")
    return Child(name, resolve_ref(uref), bind=bind, tags=tags)


def _include_section(
    name: str, spec: dict[object, object], folder: Path, parse: Parser | None
) -> Static:
    if "tags" in spec or "raw" in spec:
        raise ManifestError(
            f"include section {name!r}: tags come from the file's front-matter, not yaml"
        )
    _check_section_keys(spec, "include", name)
    rel = require_str(spec["include"], f"section {name!r} 'include'")
    return _include_file(name, rel, folder, parse)


def _include_file(name: str, rel: str, folder: Path, parse: Parser | None) -> Static:
    """An included content file. Substitution is scoped by the *core*: only the
    including unit's declared params are holes; other ``{{…}}`` tokens are literal
    — an included file never needs a ``raw`` switch.
    """
    file = safe_join(folder, rel)
    if not file.is_file():
        raise FileMissing(f"included file not found: {rel!r}", path=rel)
    front, body = split_front_matter(read_text_file(file))
    fm = parse_front_matter(front, parse) if front is not None else FrontMatter()
    parts = read_parts(body, root=file.parent)
    return Static(name, *parts, tags=fm.tags)


def _branch_section(
    name: str, spec: dict[object, object], folder: Path, parse: Parser | None,
    resolve_ref: UnitResolver | None,
) -> Section:
    """A ``type: Select`` / ``type: Arrange`` section."""
    kind = require_str(spec.get("type"), f"section {name!r} 'type'")
    if kind not in ("Select", "Arrange"):
        raise SectionKindError(
            f"section {name!r}: unknown type {kind!r} (expected Select or Arrange)"
        )
    _check_section_keys(spec, kind, name)
    tags = as_str_list(spec.get("tags", []), f"section {name!r} 'tags'")
    on = require_str(_on_field(spec), f"section {name!r} 'on'")
    if kind == "Select":
        cases = _build_cases(spec.get("cases"), folder, parse, resolve_ref, name, "cases")
        raw_default = spec.get("default")
        default = (
            require_str(raw_default, f"section {name!r} 'default'")
            if raw_default is not None
            else None
        )
        return Select(name, on=on, cases=cases, default=default, tags=tags)
    items = _build_cases(spec.get("items"), folder, parse, resolve_ref, name, "items")
    return Arrange(name, on=on, items=items, tags=tags)


def _on_field(spec: dict[object, object]) -> object:
    """The ``on`` discriminator's value.

    PyYAML (YAML 1.1) parses the bare *key* ``on`` as the boolean ``True`` — so
    ``on: tier`` arrives as ``{True: "tier"}``. Accept that, so the field need not be
    quoted. The *value* ("tier") is identical either way, so identity stays
    parser-independent (§18.8).
    """
    if "on" in spec:
        return spec["on"]
    if True in spec:
        return spec[True]
    return None


def _build_cases(
    spec: object, folder: Path, parse: Parser | None, resolve_ref: UnitResolver | None,
    section: str, what: str,
) -> dict[str, Section]:
    if not isinstance(spec, dict) or not spec:
        raise ManifestError(f"section {section!r} {what!r} must be a non-empty mapping")
    out: dict[str, Section] = {}
    for raw_key, value in spec.items():
        key = _coerce_key(raw_key, section)
        out[key] = _build_case(key, value, folder, parse, resolve_ref)
    return out


def _build_case(
    key: str, value: object, folder: Path, parse: Parser | None, resolve_ref: UnitResolver | None
) -> Section:
    """A case/item value: a path string (→ include) or a nested section mapping."""
    if isinstance(value, str):
        return _include_file(key, value, folder, parse)  # shorthand: name = the case key
    if isinstance(value, dict):
        nested = dict(value)
        nested.setdefault("name", key)  # case key is the default section name (§18.4)
        return _build_section(nested, folder, parse, resolve_ref)
    raise ManifestError(f"case {key!r} must be a path string or a section mapping")


def _coerce_key(raw: object, section: str) -> str:
    """Coerce a case/item key to str; reject the Norway bool trap (quote 'on'/'off')."""
    if isinstance(raw, bool):
        raise ManifestError(
            f"section {section!r} case key is a bool ({raw!r}); quote it "
            f'(e.g. "on"/"off") — the Norway problem'
        )
    if isinstance(raw, str | int):
        return str(raw)
    raise ManifestError(f"section {section!r} case key must be a string, got {type(raw).__name__}")


def _blob(spec: object, folder: Path, name: str) -> Blob:
    if not isinstance(spec, dict):
        raise ContentError(f"section {name!r} 'blob' must be a mapping")
    unknown = set(map(str, spec)) - {"file", "media_type"}
    if unknown:
        raise ContentError(
            f"section {name!r} 'blob': unknown key(s) {sorted(unknown)} — "
            f"a blob is {{file, media_type}}"
        )
    rel = spec.get("file")
    if not isinstance(rel, str):
        raise ContentError(f"section {name!r} 'blob.file' must be a string")
    file = safe_join(folder, rel)
    if not file.is_file():
        raise FileMissing(f"blob file not found: {rel!r}", path=rel)
    media = spec.get("media_type")
    if media is None:
        resolved = media_type_for(file.suffix)
    elif isinstance(media, str):
        resolved = media
    else:
        raise ContentError(f"section {name!r} 'blob.media_type' must be a string")
    return Blob(resolved, file.read_bytes())


def _ref(spec: object, name: str) -> Ref:
    if not isinstance(spec, dict):
        raise ContentError(f"section {name!r} 'ref' must be a mapping")
    unknown = set(map(str, spec)) - {"media_type", "uri", "fingerprint"}
    if unknown:
        raise ContentError(
            f"section {name!r} 'ref': unknown key(s) {sorted(unknown)} — "
            f"a ref is {{media_type, uri, fingerprint}}"
        )
    media = spec.get("media_type")
    uri = spec.get("uri")
    fingerprint = spec.get("fingerprint")
    if not isinstance(media, str):
        raise ContentError(f"section {name!r} 'ref.media_type' must be a string")
    if not isinstance(uri, str):
        raise ContentError(f"section {name!r} 'ref.uri' must be a string")
    if fingerprint is not None and (
        not isinstance(fingerprint, str) or not _FINGERPRINT_RE.match(fingerprint)
    ):
        raise ContentError(
            f"section {name!r} 'ref.fingerprint' must be 64 lowercase hex chars "
            f"(the SHA-256 of the referenced bytes)"
        )
    return Ref(media, uri, fingerprint)


def _raw_flag(spec: dict[object, object], name: str) -> bool:
    value = spec.get("raw", False)
    if isinstance(value, bool):
        return value
    raise ManifestError(f"section {name!r} 'raw' must be true/false")
