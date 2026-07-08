"""Load a ``.prompt`` folder (a package): assemblies + a unit index (§19).

A package is a ``*.prompt`` folder. Assemblies are ``*.assembly.yaml`` files (name =
stem); units are ``.md`` files and folders with ``unit.yaml``/``index.md`` (§18),
indexed by name (unique). ``pkg[name]`` → an ``Assembly``; ``pkg.unit(name)`` → a
``Unit``. Units are built lazily and memoized; ``child:``/part unit references resolve
against the index, with cycle detection. Cross-package ``imports`` land next.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from peisinoe_core import Assembly, MessageSpec, Unit
from peisinoe_core.templating import extract_placeholders

from .coerce import as_str_list, build_markers, build_params, check_name, require_str
from .errors import (
    CircularReference,
    DuplicateUnit,
    ImportNotFound,
    ImportPinMismatch,
    ManifestError,
    UnitNotFound,
    UnknownRole,
)
from .manifest import build_bind
from .parse import Parser, parse_file
from .unit_loader import load_unit

# Not "*.prompt.yml/yaml": GitHub Models auto-detects that pattern repo-wide and
# would mis-parse our manifests (ToolingSurvey §2).
_ASSEMBLY_SUFFIX = ".assembly.yaml"
_ASSEMBLY_KEYS = {"name", "parts", "params", "markers"}  # imports live in index.yaml
_INDEX_KEYS = {"name", "imports", "roles"}
_PART_KEYS = {"name", "unit", "bind", "role", "markers"}  # a slot
#: Always-valid roles; a package extends this via ``index.yaml`` ``roles:`` (§4.4).
_BASE_ROLES = frozenset({"system", "developer", "user", "assistant", "tool"})


@dataclass(frozen=True)
class _Import:
    """A pinned cross-package unit import (from ``index.yaml``)."""

    from_path: str  # another .prompt package, relative to this one
    unit: str  # the unit's name within it
    version: str  # full_version() pin


def load(path: str | Path, *, parse: Parser | None = None) -> Package:
    """Load the ``.prompt`` folder at ``path`` as a package."""
    folder = Path(path)
    if not folder.is_dir():
        raise ManifestError(f"package path is not a folder: {folder}", path=str(folder))
    return Package(folder, parse)


class Package:
    """A loaded package: assemblies (``pkg[name]``) over a shared unit pool."""

    def __init__(
        self, folder: Path, parse: Parser | None, *, _ext_cache: dict[Path, Package] | None = None
    ) -> None:
        self._folder = folder
        self._parse = parse
        self._name = folder.name
        self._roles: set[str] = set(_BASE_ROLES)  # base + index.yaml roles: extensions
        self._assembly_paths: dict[str, Path] = {}
        self._unit_paths: dict[str, Path] = {}
        self._imports: dict[str, _Import] = {}
        self._unit_cache: dict[str, Unit] = {}
        self._assembly_cache: dict[str, Assembly] = {}
        # One instance per package folder, shared across the whole import graph
        # (root included). This is what makes cross-package cycles DETECTABLE: an
        # import that loops back reaches the *same* Package instance, whose
        # in-progress `_building` guard then raises a coded CircularReference
        # instead of recursing forever through fresh instances.
        self._ext_cache: dict[Path, Package] = _ext_cache if _ext_cache is not None else {}
        self._ext_cache[folder.resolve()] = self
        self._building: set[str] = set()
        self._discover()
        self._load_index()

    @property
    def name(self) -> str:
        return self._name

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
        check_name(name, "unit name")
        if name in self._unit_paths:
            raise DuplicateUnit(f"two units named {name!r} in package {self._folder.name!r}")
        self._unit_paths[name] = path

    def _load_index(self) -> None:
        index = self._folder / "index.yaml"
        if not index.is_file():
            return
        data = parse_file(self._parse, index)
        if not isinstance(data, dict):
            raise ManifestError("index.yaml must be a mapping", path=str(index))
        unknown = set(map(str, data)) - _INDEX_KEYS
        if unknown:
            raise ManifestError(f"index.yaml: unknown key(s) {sorted(unknown)}", path=str(index))
        raw_name = data.get("name")
        if raw_name is not None:
            self._name = require_str(raw_name, "index.yaml 'name'")
        raw_roles = data.get("roles")
        if raw_roles is not None:
            extensions = as_str_list(raw_roles, "index.yaml 'roles'")
            for role in extensions:
                check_name(role, "role")
            self._roles |= set(extensions)
        self._imports = self._parse_imports(data.get("imports") or {})

    def _parse_imports(self, spec: object) -> dict[str, _Import]:
        if not isinstance(spec, dict):
            raise ManifestError("index.yaml 'imports' must be a mapping")
        out: dict[str, _Import] = {}
        for raw_key, raw_val in spec.items():
            key = require_str(raw_key, "import name")
            if key in self._unit_paths:
                raise DuplicateUnit(f"import {key!r} collides with a local unit")
            if not isinstance(raw_val, dict):
                raise ManifestError(f"import {key!r} must be a mapping")
            out[key] = _Import(
                from_path=require_str(raw_val.get("from"), f"import {key!r} 'from'"),
                unit=require_str(raw_val.get("unit"), f"import {key!r} 'unit'"),
                version=require_str(raw_val.get("version"), f"import {key!r} 'version'"),
            )
        return out

    def assemblies(self) -> list[str]:
        return sorted(self._assembly_paths)

    def units(self) -> list[str]:
        return sorted(self._unit_paths)

    def unit(self, name: str) -> Unit:
        """Build (and memoize) the unit named ``name``; resolves ``child:`` recursively."""
        if name in self._unit_cache:
            return self._unit_cache[name]
        if name in self._building:
            raise CircularReference(
                f"circular unit reference at {name!r} (package {self._folder.name!r})"
            )
        if name in self._imports:
            return self._resolve_import(name)
        if name not in self._unit_paths:
            raise UnitNotFound(f"no unit named {name!r} in package {self._folder.name!r}")
        self._building.add(name)
        try:
            unit = load_unit(self._unit_paths[name], parse=self._parse, resolve_ref=self.unit)
        finally:
            self._building.discard(name)
        self._unit_cache[name] = unit
        return unit

    def _resolve_import(self, name: str) -> Unit:
        spec = self._imports[name]
        ext_folder = (self._folder / spec.from_path).resolve()
        if not ext_folder.is_dir():
            raise ImportNotFound(f"import {name!r}: package {spec.from_path!r} not found")
        ext = self._ext_cache.get(ext_folder)
        if ext is None:
            # registers itself in the SHARED cache, so a loop back to any package
            # already on the import path reuses that instance (cycle-detectable)
            ext = Package(ext_folder, self._parse, _ext_cache=self._ext_cache)
        try:
            unit = ext.unit(spec.unit)
        except UnitNotFound as exc:
            raise ImportNotFound(
                f"import {name!r}: unit {spec.unit!r} not in {spec.from_path!r}"
            ) from exc
        actual = unit.full_version()
        if actual != spec.version:
            raise ImportPinMismatch(
                f"import {name!r}: pinned {spec.version!r} but resolved {actual!r} (re-pin)"
            )
        self._unit_cache[name] = unit
        return unit

    def __getitem__(self, name: str) -> Assembly:
        return self.assembly(name)

    def assembly(self, name: str) -> Assembly:
        """The assembly named ``name`` (the ``<name>.assembly.yaml`` file's stem)."""
        if name in self._assembly_cache:
            return self._assembly_cache[name]
        if name not in self._assembly_paths:
            raise KeyError(f"no assembly {name!r}; have {self.assemblies()}")
        built = self._build_assembly(name, self._assembly_paths[name])
        self._assembly_cache[name] = built
        return built

    def _build_assembly(self, key: str, path: Path) -> Assembly:
        data = parse_file(self._parse, path)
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
        check_name(name, "assembly name")
        parts = data.get("parts")
        if not isinstance(parts, list) or not parts:
            raise ManifestError(f"{path.name} 'parts' must be a non-empty list", path=str(path))
        messages = tuple(self._build_part(part, path) for part in parts)
        params = build_params(data.get("params") or {})
        if params:
            # An assembly's inputs are INFERRED from binds; params only annotate
            # them — a declared param no bind references is an authoring mistake.
            referenced: set[str] = set()
            for m in messages:
                for expr in m.bind.values():
                    if isinstance(expr, str):
                        referenced.update(extract_placeholders(expr))
            unused = sorted(p.name for p in params if p.name not in referenced)
            if unused:
                raise ManifestError(
                    f"{path.name}: params {unused} are not referenced by any part bind — "
                    f"assembly inputs are inferred from binds; params only annotate them",
                    path=str(path),
                )
        raw_markers = data.get("markers")
        markers = build_markers(raw_markers, path.name) if raw_markers is not None else None
        return Assembly(name, messages, params=params, markers=markers)

    def _build_part(self, spec: object, path: Path) -> MessageSpec:
        if not isinstance(spec, dict):
            raise ManifestError(f"{path.name}: each part must be a mapping", path=str(path))
        unknown = {str(key) for key in spec} - _PART_KEYS
        if unknown:
            raise ManifestError(
                f"{path.name}: unknown key(s) {sorted(unknown)} in a part — a part is "
                f"{{name, unit, bind?, role?}} (reference a unit with 'unit:', not 'child:')",
                path=str(path),
            )
        name = require_str(spec.get("name"), f"{path.name} part 'name'")  # identifier, not a role
        check_name(name, "part name")
        uref = require_str(spec.get("unit"), f"{path.name} part 'unit'")
        bind = build_bind(spec.get("bind", {}), f"part {name!r}")
        raw_markers = spec.get("markers")
        markers = build_markers(raw_markers, f"part {name!r}") if raw_markers is not None else None
        raw_role = spec.get("role")
        role = require_str(raw_role, f"{path.name} part 'role'") if raw_role is not None else None
        if role is not None and role not in self._roles:
            raise UnknownRole(
                f"{path.name} part role {role!r} is not a declared role — "
                f"roles are {sorted(self._roles)} (add it to index.yaml 'roles:' if intentional)",
                path=str(path),
            )
        # The core validates bind coverage; role is an optional label from the vocabulary (§4.4).
        return MessageSpec(role, self.unit(uref), bind, markers=markers)
