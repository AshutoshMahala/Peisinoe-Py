"""Load a ``.prompt`` folder (a package): assemblies + a unit index (§19).

A package is a ``*.prompt`` folder. Assemblies are ``*.prompt.yaml`` files (name =
stem); units are ``.md`` files and folders with ``unit.yaml``/``index.md`` (§18),
indexed by name (unique). ``pkg[name]`` → an ``Assembly``; ``pkg.unit(name)`` → a
``Unit``. Units are built lazily and memoized; ``child:``/part unit references resolve
against the index, with cycle detection. Cross-package ``imports`` land next.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from peisinoe_core import Assembly, MessageSpec, Role, Unit

from .coerce import require_str
from .errors import CircularReference, DuplicateUnit, ManifestError, UnitNotFound
from .manifest import build_bind
from .parse import Parser, resolve_parser
from .unit_loader import load_unit

_ASSEMBLY_SUFFIX = ".prompt.yaml"
_ASSEMBLY_KEYS = {"name", "parts"}  # assembly-level params/imports arrive later


def load(path: str | Path, *, parse: Parser | None = None) -> Package:
    """Load the ``.prompt`` folder at ``path`` as a package."""
    folder = Path(path)
    if not folder.is_dir():
        raise ManifestError(f"package path is not a folder: {folder}", path=str(folder))
    return Package(folder, parse)


class Package:
    """A loaded package: assemblies (``pkg[name]``) over a shared unit pool."""

    def __init__(self, folder: Path, parse: Parser | None) -> None:
        self._folder = folder
        self._parse = parse
        self._assembly_paths: dict[str, Path] = {}
        self._unit_paths: dict[str, Path] = {}
        self._unit_cache: dict[str, Unit] = {}
        self._assembly_cache: dict[str, Assembly] = {}
        self._building: set[str] = set()
        self._discover()

    def _discover(self) -> None:
        for entry in sorted(self._folder.iterdir()):
            name = entry.name
            if name.startswith((".", "_")) or name == "index.yaml":
                continue  # infrastructure
            if entry.is_file() and name.endswith(_ASSEMBLY_SUFFIX):
                self._assembly_paths[name[: -len(_ASSEMBLY_SUFFIX)]] = entry
            elif entry.is_file() and entry.suffix == ".md":
                self._add_unit(entry.stem, entry)
            elif entry.is_dir() and (
                (entry / "unit.yaml").is_file() or (entry / "index.md").is_file()
            ):
                self._add_unit(name, entry)

    def _add_unit(self, name: str, path: Path) -> None:
        if name in self._unit_paths:
            raise DuplicateUnit(f"two units named {name!r} in package {self._folder.name!r}")
        self._unit_paths[name] = path

    def assemblies(self) -> list[str]:
        return sorted(self._assembly_paths)

    def units(self) -> list[str]:
        return sorted(self._unit_paths)

    def unit(self, name: str) -> Unit:
        """Build (and memoize) the unit named ``name``; resolves ``child:`` recursively."""
        if name in self._unit_cache:
            return self._unit_cache[name]
        if name in self._building:
            raise CircularReference(f"circular unit reference at {name!r}")
        if name not in self._unit_paths:
            raise UnitNotFound(f"no unit named {name!r} in package {self._folder.name!r}")
        self._building.add(name)
        try:
            unit = load_unit(self._unit_paths[name], parse=self._parse, resolve_ref=self.unit)
        finally:
            self._building.discard(name)
        self._unit_cache[name] = unit
        return unit

    def __getitem__(self, name: str) -> Assembly:
        return self.assembly(name)

    def assembly(self, name: str) -> Assembly:
        """The assembly named ``name`` (the ``<name>.prompt.yaml`` file's stem)."""
        if name in self._assembly_cache:
            return self._assembly_cache[name]
        if name not in self._assembly_paths:
            raise KeyError(f"no assembly {name!r}; have {self.assemblies()}")
        built = self._build_assembly(name, self._assembly_paths[name])
        self._assembly_cache[name] = built
        return built

    def _build_assembly(self, key: str, path: Path) -> Assembly:
        data = resolve_parser(self._parse)(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ManifestError(f"{path.name} must be a mapping", path=str(path))
        unknown = set(map(str, data)) - _ASSEMBLY_KEYS
        if unknown:
            raise ManifestError(
                f"{path.name}: unsupported key(s) {sorted(unknown)} "
                f"(assembly-level params/imports arrive later)",
                path=str(path),
            )
        raw_name = data.get("name")
        name = require_str(raw_name, f"{path.name} 'name'") if raw_name is not None else key
        parts = data.get("parts")
        if not isinstance(parts, list) or not parts:
            raise ManifestError(f"{path.name} 'parts' must be a non-empty list", path=str(path))
        messages = tuple(self._build_part(part, path) for part in parts)
        return Assembly(name, messages)

    def _build_part(self, spec: object, path: Path) -> MessageSpec:
        if not isinstance(spec, dict):
            raise ManifestError(f"{path.name}: each part must be a mapping", path=str(path))
        role = require_str(spec.get("name"), f"{path.name} part 'name'")
        uref = require_str(spec.get("unit"), f"{path.name} part 'unit'")
        bind = build_bind(spec.get("bind", {}), f"part {role!r}")
        # The core validates the role (system/user/assistant) and bind coverage.
        return MessageSpec(cast(Role, role), self.unit(uref), bind)
