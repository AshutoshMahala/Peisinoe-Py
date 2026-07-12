"""Storage-loader diagnostics — WDP errors under Component ``Load``.

Reuses the core's ``WDPCode`` / ``Severity`` / ``Diagnostic`` (the generic
diagnostic foundation); the loader owns its Component/Primary *vocabulary* as
plain strings, so the core stays unaware of the tools layer. Codes follow
``architecture/StorageLoaderPlan.md`` §5.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar

from peisinoe_core import Diagnostic, Sequence, Severity, WDPCode

_COMPONENT = "Load"


class StorageError(Exception):
    """Base for storage-loader errors; embeds a WDP ``E.Load.*`` diagnostic."""

    primary: ClassVar[str] = ""
    sequence: ClassVar[Sequence | int] = Sequence.INVALID
    _summary: ClassVar[str] = ""

    def __init__(
        self,
        message: str = "",
        *,
        path: str | None = None,
        fields: Mapping[str, object] | None = None,
    ) -> None:
        body = message or self._summary
        if self.primary:
            code = WDPCode.of(Severity.ERROR, _COMPONENT, self.primary, self.sequence)
            self.diagnostic: Diagnostic | None = Diagnostic(code, body, path, dict(fields or {}))
            super().__init__(str(self.diagnostic))
        else:  # abstract base raised directly — format defensively, no code
            self.diagnostic = None
            super().__init__(body)


class ParserUnavailable(StorageError):
    """``E.Load.Manifest.UNAVAILABLE`` — no parser and PyYAML is not installed."""

    primary = "Manifest"
    sequence = Sequence.UNAVAILABLE
    _summary = "no YAML parser: install the [storage] extra (pyyaml) or pass parse=..."


class PathEscape(StorageError):
    """``E.Load.Path.DENIED`` — absolute, contains ``..``, or escapes the root."""

    primary = "Path"
    sequence = Sequence.DENIED
    _summary = "path is absolute, contains '..', or escapes the bundle root"


class FileMissing(StorageError):
    """``E.Load.File.MISSING`` — a referenced content file is absent."""

    primary = "File"
    sequence = Sequence.MISSING
    _summary = "a referenced content file is absent"


class FrontMatterError(StorageError):
    """``E.Load.Manifest.INVALID`` — a malformed front-matter block."""

    primary = "Manifest"
    sequence = Sequence.INVALID
    _summary = "malformed front-matter"


class BundleNotFound(StorageError):
    """``E.Load.Bundle.NOT_FOUND`` — a folder is not a unit (no unit.yaml/index.md)."""

    primary = "Bundle"
    sequence = Sequence.NOT_FOUND
    _summary = "folder is not a unit (needs unit.yaml or index.md)"


class ManifestError(StorageError):
    """``E.Load.Manifest.INVALID`` — a malformed ``unit.yaml`` (shape / params)."""

    primary = "Manifest"
    sequence = Sequence.INVALID
    _summary = "malformed unit.yaml"


class SectionKindError(StorageError):
    """``E.Load.Kind.INVALID`` — an unknown or not-yet-supported section kind."""

    primary = "Kind"
    sequence = Sequence.INVALID
    _summary = "unknown section kind"


class ContentError(StorageError):
    """``E.Load.Content.INVALID`` — a malformed ``blob``/``ref`` spec."""

    primary = "Content"
    sequence = Sequence.INVALID
    _summary = "malformed content section"


class UnitNotFound(StorageError):
    """``E.Load.Unit.NOT_FOUND`` — a ``child:``/part references a missing unit."""

    primary = "Unit"
    sequence = Sequence.NOT_FOUND
    _summary = "referenced unit not found in the package"


class DuplicateUnit(StorageError):
    """``E.Load.Unit.DUPLICATE`` — two units share a name in one package."""

    primary = "Unit"
    sequence = Sequence.DUPLICATE
    _summary = "two units share a name in the package"


class CircularReference(StorageError):
    """``E.Load.Unit.031`` — a unit transitively references itself (via ``child:``)."""

    primary = "Unit"
    sequence = 31  # project-specific CYCLE (mirrors the core's E.Build.Unit.031)
    _summary = "circular unit reference"


class ImportNotFound(StorageError):
    """``E.Load.Import.NOT_FOUND`` — an imported package or unit can't be resolved."""

    primary = "Import"
    sequence = Sequence.NOT_FOUND
    _summary = "imported package or unit not found"


class InvalidName(StorageError):
    """``E.Load.Name.INVALID`` — a unit/assembly/part name or role breaks the lexical rule."""

    primary = "Name"
    sequence = Sequence.INVALID
    _summary = "invalid name (must match [A-Za-z_][A-Za-z0-9_.-]*)"


class UnknownRole(StorageError):
    """``E.Load.Role.NOT_FOUND`` — a part's role is not in the package's vocabulary."""

    primary = "Role"
    sequence = Sequence.NOT_FOUND
    _summary = "part role is not a declared role"


class InvalidRef(StorageError):
    """``E.Load.Ref.INVALID`` — a malformed ``name@version#hash`` reference."""

    primary = "Ref"
    sequence = Sequence.INVALID
    _summary = "invalid reference (name@version#hash)"


class RefMismatch(StorageError):
    """``E.Load.Ref.MISMATCH`` — a ``#hash`` != the resolved ``full_version()``."""

    primary = "Ref"
    sequence = Sequence.MISMATCH
    _summary = "reference hash does not match the resolved object"


class AmbiguousVersion(StorageError):
    """``E.Load.Version.CONFLICT`` — a bare lookup where several versions coexist."""

    primary = "Version"
    sequence = Sequence.CONFLICT
    _summary = "several versions exist; address one with name@<version>"


class VersionNotFound(StorageError):
    """``E.Load.Version.NOT_FOUND`` — a requested ``@version`` is not present."""

    primary = "Version"
    sequence = Sequence.NOT_FOUND
    _summary = "requested version not found"
