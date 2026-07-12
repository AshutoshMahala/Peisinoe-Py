"""Load a ``.prompt`` folder (a package): assemblies + a unit index (§19).

A package is a ``*.prompt`` folder. Assemblies are ``*.assembly.yaml`` files (name =
stem); units are ``.md`` files and folders with ``unit.yaml``/``index.md`` (§18),
indexed by **(name, version)** (§VersionAddressing). ``pkg[name]`` → an ``Assembly``;
``pkg.unit(name)`` → a ``Unit``. Both accept a ``name@version#hash`` reference or
explicit ``version=``/``sha=`` kwargs. Units are built lazily and memoized;
``unit:`` references resolve against the index, with cycle detection. Cross-package
``imports`` (``index.yaml``) resolve by name, optionally ``name@version`` — never by
written hash: hashes are computed, not written (git records the whole tree; a caller
who needs a content assertion says ``#hash`` at the call site).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from peisinoe_core import Assembly, MessageSpec, Unit
from peisinoe_core.templating import extract_placeholders

from .coerce import (
    as_str_list,
    build_markers,
    build_params,
    check_name,
    coerce_version,
    require_str,
)
from .errors import (
    AmbiguousVersion,
    CircularReference,
    DuplicateUnit,
    ImportNotFound,
    InvalidRef,
    ManifestError,
    RefMismatch,
    UnitNotFound,
    UnknownRole,
    VersionNotFound,
)
from .frontmatter import FrontMatter, parse_front_matter, split_front_matter
from .manifest import build_bind
from .parse import Parser, parse_file, read_text_file
from .refs import ParsedRef, check_sha, parse_ref
from .unit_loader import load_unit

# Not "*.prompt.yml/yaml": GitHub Models auto-detects that pattern repo-wide and
# would mis-parse our manifests (ToolingSurvey §2).
_ASSEMBLY_SUFFIX = ".assembly.yaml"
_ASSEMBLY_KEYS = {"name", "parts", "params", "markers", "version"}  # imports: index.yaml
_INDEX_KEYS = {"name", "imports", "roles"}
_PART_KEYS = {"name", "unit", "bind", "role", "markers"}  # a slot
#: Always-valid roles; a package extends this via ``index.yaml`` ``roles:`` (§4.4).
_BASE_ROLES = frozenset({"system", "developer", "user", "assistant", "tool"})

#: name -> {version-or-None -> path}. ``None`` keys an unversioned entry.
_VersionIndex = dict[str, dict[str | None, Path]]


@dataclass(frozen=True)
class _Import:
    """A cross-package unit import (from ``index.yaml``)."""

    from_path: str  # another .prompt package, relative to this one
    unit: str  # the unit's name within it, possibly "name@version"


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
        self._assembly_index: _VersionIndex = {}
        self._unit_index: _VersionIndex = {}
        self._imports: dict[str, _Import] = {}
        # Caches key on the resolved *path*, so "greet" and "greet@v1" (when v1 is
        # the only version) reuse one built object. Imports have no local path.
        self._unit_cache: dict[Path, Unit] = {}
        self._assembly_cache: dict[Path, Assembly] = {}
        self._import_cache: dict[str, Unit] = {}
        # One instance per package folder, shared across the whole import graph
        # (root included). This is what makes cross-package cycles DETECTABLE: an
        # import that loops back reaches the *same* Package instance, whose
        # in-progress `_building` guard then raises a coded CircularReference
        # instead of recursing forever through fresh instances.
        self._ext_cache: dict[Path, Package] = _ext_cache if _ext_cache is not None else {}
        self._ext_cache[folder.resolve()] = self
        self._building: set[Path] = set()
        self._discover()
        self._load_index()

    @property
    def name(self) -> str:
        return self._name

    # -- discovery: a light (name, version) metadata scan -----------------------
    # Reads only name/version from each file up front (VersionAddressing §3.5); unit
    # construction stays lazy (sections/embeds/children compile on first access).

    def _discover(self) -> None:
        for entry in sorted(self._folder.iterdir()):
            name = entry.name
            if name.startswith((".", "_")) or name == "index.yaml":
                continue  # infrastructure
            if entry.is_file() and name.endswith(_ASSEMBLY_SUFFIX):
                stem = name[: -len(_ASSEMBLY_SUFFIX)]
                uname, version = self._scan_manifest_meta(entry, stem)
                self._index(self._assembly_index, uname, version, entry, "assembly")
            elif entry.is_file() and entry.suffix == ".md":
                uname, version = self._scan_frontmatter_meta(entry, entry.stem)
                self._index(self._unit_index, uname, version, entry, "unit")
            elif entry.is_dir() and (
                (entry / "unit.yaml").is_file() or (entry / "index.md").is_file()
            ):
                uname, version = self._scan_folder_meta(entry)
                self._index(self._unit_index, uname, version, entry, "unit")

    def _index(
        self, index: _VersionIndex, name: str, version: str | None, path: Path, what: str
    ) -> None:
        check_name(name, f"{what} name")
        bucket = index.setdefault(name, {})
        if version in bucket:
            label = "unversioned" if version is None else f"version {version!r}"
            raise DuplicateUnit(
                f"two {what}s named {name!r} ({label}) in package {self._folder.name!r}"
            )
        bucket[version] = path

    def _scan_frontmatter_meta(self, file: Path, stem: str) -> tuple[str, str | None]:
        """(name, version) for an L1 ``.md`` / L2 ``index.md`` from its front-matter."""
        front, _ = split_front_matter(read_text_file(file))
        fm = parse_front_matter(front, self._parse) if front is not None else FrontMatter()
        self._require_name_with_version(fm.name, fm.version, str(file))
        return (fm.name or stem), fm.version

    def _scan_folder_meta(self, folder: Path) -> tuple[str, str | None]:
        manifest = folder / "unit.yaml"
        if manifest.is_file():
            data = parse_file(self._parse, manifest)
            if not isinstance(data, dict):
                raise ManifestError("unit.yaml must be a mapping", path=str(manifest))
            raw_name = data.get("name")
            raw_version = data.get("version")
            name = require_str(raw_name, "unit.yaml 'name'") if raw_name is not None else None
            version = (
                coerce_version(raw_version, "unit.yaml 'version'")
                if raw_version is not None
                else None
            )
            self._require_name_with_version(name, version, str(manifest))
            return (name or folder.name), version
        return self._scan_frontmatter_meta(folder / "index.md", folder.name)

    def _scan_manifest_meta(self, path: Path, stem: str) -> tuple[str, str | None]:
        """(name, version) for a ``*.assembly.yaml`` — a full parse, two keys read."""
        data = parse_file(self._parse, path)
        if not isinstance(data, dict):
            raise ManifestError(f"{path.name} must be a mapping", path=str(path))
        raw_name = data.get("name")
        raw_version = data.get("version")
        name = require_str(raw_name, f"{path.name} 'name'") if raw_name is not None else None
        version = (
            coerce_version(raw_version, f"{path.name} 'version'")
            if raw_version is not None
            else None
        )
        self._require_name_with_version(name, version, str(path))
        return (name or stem), version

    def _require_name_with_version(
        self, name: str | None, version: str | None, path: str
    ) -> None:
        """D5: a ``version:`` needs an explicit ``name:``.

        Versioned siblings share one identity by declaring the same ``name:`` over
        distinct filenames; without an explicit name the filename stem would become
        the name and leak into the hash (``greet_v1`` instead of ``greet``).
        """
        if version is not None and name is None:
            raise ManifestError(
                f"{path}: 'version' is set but 'name' is not — declare an explicit "
                f"'name:' so versioned siblings share one identity (otherwise the "
                f"filename stem leaks into the hash)",
                path=path,
            )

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
        raw_imports = data.get("imports")
        self._imports = self._parse_imports({} if raw_imports is None else raw_imports)

    def _parse_imports(self, spec: object) -> dict[str, _Import]:
        if not isinstance(spec, dict):
            raise ManifestError("index.yaml 'imports' must be a mapping")
        out: dict[str, _Import] = {}
        for raw_key, raw_val in spec.items():
            key = require_str(raw_key, "import name")
            if key in self._unit_index:
                raise DuplicateUnit(f"import {key!r} collides with a local unit")
            if not isinstance(raw_val, dict):
                raise ManifestError(f"import {key!r} must be a mapping")
            unknown = set(map(str, raw_val)) - {"from", "unit"}
            if unknown:
                # An import is {from, unit} and nothing else — hashes are computed,
                # never written into files, so there is no key that carries one.
                raise ManifestError(
                    f"import {key!r}: unknown key(s) {sorted(unknown)} — an import "
                    f"is {{from, unit}}; select a versioned source unit with "
                    f"'unit: name@version', verify content at a call site with "
                    f"unit('name#hash') or in CI"
                )
            uref = require_str(raw_val.get("unit"), f"import {key!r} 'unit'")
            parsed = parse_ref(uref)  # accepts name@version; rejects malformed
            if parsed.sha is not None:
                raise ManifestError(
                    f"import {key!r}: '#hash' is not allowed in 'unit:' — hashes are "
                    f"never written to files; verify at a call site with "
                    f"unit('{key}#…') or in CI"
                )
            out[key] = _Import(
                from_path=require_str(raw_val.get("from"), f"import {key!r} 'from'"),
                unit=uref,
            )
        return out

    # -- introspection ----------------------------------------------------------

    def assemblies(self) -> list[str]:
        return sorted(self._assembly_index)

    def units(self) -> list[str]:
        return sorted(self._unit_index)

    def versions(self, name: str) -> tuple[str | None, ...]:
        """Declared versions of unit (or assembly) ``name`` — display-sorted.

        Order is lexicographic for *determinism*, not precedence (unversioned →
        ``None``, sorted first); the library never reads one version as newer.
        """
        for index in (self._unit_index, self._assembly_index):
            if name in index:
                return tuple(
                    sorted(index[name], key=lambda v: (v is not None, v or ""))
                )
        raise UnitNotFound(f"no unit or assembly named {name!r} in package {self._folder.name!r}")

    # -- units ------------------------------------------------------------------

    def unit(self, ref: str, *, version: str | None = None, sha: str | None = None) -> Unit:
        """Build (and memoize) the unit addressed by ``ref`` (``name@version#hash``)."""
        name, version, sha = self._merge_ref(ref, version, sha)
        if name in self._imports:
            built = self._resolve_import(name, version)
        else:
            built = self._resolve_local_unit(name, version)
        if sha is not None:
            self._verify_sha(built, self._describe(name, version), sha)
        return built

    def _resolve_local_unit(self, name: str, version: str | None) -> Unit:
        path = self._select(self._unit_index, name, version, "unit")
        if path in self._unit_cache:
            return self._unit_cache[path]
        if path in self._building:
            raise CircularReference(
                f"circular unit reference at {name!r} (package {self._folder.name!r})"
            )
        self._building.add(path)
        try:
            unit = load_unit(path, parse=self._parse, resolve_ref=self.unit)
        finally:
            self._building.discard(path)
        self._unit_cache[path] = unit
        return unit

    def _resolve_import(self, name: str, version: str | None) -> Unit:
        if version is not None:
            raise VersionNotFound(
                f"{name!r} is an import; its source version is fixed in index.yaml "
                f"('unit: name@version'), not addressable here"
            )
        if name in self._import_cache:
            return self._import_cache[name]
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
            unit = ext.unit(spec.unit)  # spec.unit may carry @version → selected there
        except UnitNotFound as exc:
            raise ImportNotFound(
                f"import {name!r}: unit {spec.unit!r} not in {spec.from_path!r}"
            ) from exc
        self._import_cache[name] = unit
        return unit

    # -- assemblies -------------------------------------------------------------

    def __getitem__(self, name: str) -> Assembly:
        return self.assembly(name)

    def assembly(
        self, ref: str, *, version: str | None = None, sha: str | None = None
    ) -> Assembly:
        """The assembly addressed by ``ref`` (``<name>.assembly.yaml`` stem + version)."""
        name, version, sha = self._merge_ref(ref, version, sha)
        if name not in self._assembly_index:
            raise KeyError(f"no assembly {name!r}; have {self.assemblies()}")
        path = self._select(self._assembly_index, name, version, "assembly")
        if path in self._assembly_cache:
            built = self._assembly_cache[path]
        else:
            built = self._build_assembly(name, path)
            self._assembly_cache[path] = built
        if sha is not None:
            self._verify_sha(built, self._describe(name, version), sha)
        return built

    # -- reference resolution ---------------------------------------------------

    def _merge_ref(
        self, ref: str, version: str | None, sha: str | None
    ) -> tuple[str, str | None, str | None]:
        """Parse ``ref`` and fold in explicit kwargs; reject giving the same twice."""
        parsed: ParsedRef = parse_ref(ref)
        if parsed.version is not None and version is not None:
            raise InvalidRef("version given both in the reference and as version=")
        if parsed.sha is not None and sha is not None:
            raise InvalidRef("sha given both in the reference and as sha=")
        eff_version = parsed.version if parsed.version is not None else version
        eff_sha = parsed.sha if parsed.sha is not None else sha
        if eff_version is not None:
            coerce_version(eff_version, "version=")  # validate the kwarg form too
        if eff_sha is not None:
            check_sha(eff_sha, "sha=")
        return parsed.name, eff_version, eff_sha

    def _select(
        self, index: _VersionIndex, name: str, version: str | None, what: str
    ) -> Path:
        if name not in index:
            raise UnitNotFound(f"no {what} named {name!r} in package {self._folder.name!r}")
        bucket = index[name]
        if version is None:
            if len(bucket) == 1:
                return next(iter(bucket.values()))
            raise AmbiguousVersion(
                f"{what} {name!r} has versions {self._version_labels(bucket)}; "
                f"address one with {name}@<version>"
            )
        if version in bucket:
            return bucket[version]
        raise VersionNotFound(
            f"{what} {name!r} has no version {version!r}; available: "
            f"{self._version_labels(bucket)}"
        )

    @staticmethod
    def _version_labels(bucket: dict[str | None, Path]) -> list[str]:
        return sorted(
            ("<unversioned>" if v is None else v) for v in bucket
        )

    @staticmethod
    def _describe(name: str, version: str | None) -> str:
        return name if version is None else f"{name}@{version}"

    @staticmethod
    def _verify_sha(obj: Unit | Assembly, desc: str, sha: str) -> None:
        actual = obj.full_version()
        if not actual.startswith(sha):
            raise RefMismatch(
                f"{desc}: expected #{sha} but full_version is {actual} "
                f"(the content changed, or the hash is wrong)"
            )

    # -- assembly build ---------------------------------------------------------

    def _build_assembly(self, key: str, path: Path) -> Assembly:
        data = parse_file(self._parse, path)
        if not isinstance(data, dict):
            raise ManifestError(f"{path.name} must be a mapping", path=str(path))
        unknown = set(map(str, data)) - _ASSEMBLY_KEYS
        if unknown:
            raise ManifestError(
                f"{path.name}: unsupported key(s) {sorted(unknown)}",
                path=str(path),
            )
        raw_name = data.get("name")
        name = require_str(raw_name, f"{path.name} 'name'") if raw_name is not None else key
        check_name(name, "assembly name")
        parts = data.get("parts")
        if not isinstance(parts, list) or not parts:
            raise ManifestError(f"{path.name} 'parts' must be a non-empty list", path=str(path))
        messages = tuple(self._build_part(part, path) for part in parts)
        raw_params = data.get("params")
        params, _ = build_params({} if raw_params is None else raw_params)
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
