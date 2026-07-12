# Reference: error codes

Peisinoe's public `PeisinoeError` and `StorageError` subclasses carry coded
diagnostics of the form `peisinoe:E.<Component>.<Primary>.<NNN>` (the
project's Waddling Diagnostic Protocol). Catch by class, match
programmatically by code. Base classes
(`PeisinoeError`, `BuildError`, `ResolveError`, `MaterializeError`,
`HashError`, `StorageError`) are groupings for `except` clauses and carry no
code themselves.

Known gap (0.1.0): some *construction invariants* (empty section names,
zero-part sections) still raise bare `ValueError` — a sweep to coded
diagnostics is queued.

## Core (`peisinoe_core.errors`)

| Class | Code | Raised when |
|---|---|---|
| `DuplicateParam` | `E.Build.Input.007` | two params share a name in one unit |
| `DuplicateSection` | `E.Build.Section.007` | two sections share a name in one unit |
| `UndeclaredPlaceholder` | `E.Build.Placeholder.021` | an explicit `Input`, branch discriminator (`Select.on`/`Arrange.on`), or bind references a param the enclosing unit does not declare (plain text `{{tokens}}` naming no param stay literal by design) |
| `UnboundChildParam` | `E.Build.Bind.001` | a bind misses / over-covers a child unit's params |
| `UnknownCaseDefault` | `E.Build.Default.021` | a `Select` default names no case |
| `CircularUnit` | `E.Build.Unit.031` | a unit transitively contains itself |
| `InvalidMarker` | `E.Build.Marker.003` | a marker key/value breaks the str → str/int/bool rule |
| `BuildValidationError` | `E.Build.Section.032` | several construction problems, aggregated |
| `MissingInput` | `E.Resolve.Input.001` | a required input was not supplied |
| `InvalidInputType` | `E.Resolve.Input.002` | an input value has an unsupported shape (bool, float, mixed list, …) |
| `UnknownInput` | `E.Resolve.Input.003` | an input names no declared param |
| `InputValidationError` | `E.Resolve.Input.032` | several input problems, aggregated |
| `PlaceholderUnbound` | `E.Resolve.Placeholder.001` | a hole/bind references an unbound param |
| `PlaceholderTypeError` | `E.Resolve.Placeholder.002` | a non-scalar (binary / list) reached a text splice |
| `NoCaseMatched` | `E.Resolve.Select.021` | a `Select` value matches no case and there is no default |
| `UnselectableInput` | `E.Resolve.Select.002` | a `Select` discriminator is not a scalar |
| `UnknownArrangeKey` | `E.Resolve.Select.003` | an `Arrange` key names no item |
| `CircularBinding` | `E.Resolve.Bind.031` | reserved for bind cycles; not currently emitted |
| `UnhashableContent` | `E.Hash.Content.001` | a `Ref` without a `fingerprint` reached a hash |
| `NotTextOnly` | `E.Materialize.Content.009` | `materialize_text()` met a non-text part |
| `ContentLoadError` | `E.Materialize.Content.027` | a `Ref`'s bytes could not be loaded |
| `FingerprintMismatch` | `E.Materialize.Fingerprint.025` | loaded bytes do not match the declared fingerprint |
| `SerializationError` | `E.Serialize.Data.003` | an artifact could not be (de)serialized |
| `UnknownKind` | `E.Serialize.Kind.009` | an artifact carries an unknown tag (often: produced by a newer Peisinoe — upgrade the reader or regenerate) |

## Storage loader (`peisinoe_tools.storage.errors`)

| Class | Code | Raised when |
|---|---|---|
| `ParserUnavailable` | `E.Load.Manifest.027` | no `parse=` given and PyYAML is not installed |
| `ManifestError` | `E.Load.Manifest.003` | a malformed manifest (shape, unknown keys, params, coercion) |
| `FrontMatterError` | `E.Load.Manifest.003` | a malformed front-matter block |
| `FileMissing` | `E.Load.File.001` | a referenced content file is absent |
| `PathEscape` | `E.Load.Path.008` | a path escapes the unit-bundle root |
| `SectionKindError` | `E.Load.Kind.003` | an unknown/ambiguous section kind |
| `ContentError` | `E.Load.Content.003` | a malformed `blob:`/`ref:` spec, or a binary param placed inline in text |
| `BundleNotFound` | `E.Load.Bundle.021` | a folder is neither `unit.yaml` nor `index.md` |
| `UnitNotFound` | `E.Load.Unit.021` | a reference names no unit in the package |
| `DuplicateUnit` | `E.Load.Unit.007` | two units share a (name, version) |
| `CircularReference` | `E.Load.Unit.031` | unit references form a cycle (cross-package included) |
| `ImportNotFound` | `E.Load.Import.021` | an imported package/unit cannot be resolved |
| `InvalidName` | `E.Load.Name.003` | a name/role breaks the lexical rule |
| `UnknownRole` | `E.Load.Role.021` | a part's role is neither base nor declared |
| `InvalidRef` | `E.Load.Ref.003` | a malformed `name@version#hash` reference |
| `RefMismatch` | `E.Load.Ref.002` | a `#hash` does not match the resolved `full_version()` |
| `AmbiguousVersion` | `E.Load.Version.023` | a bare lookup where several versions coexist |
| `VersionNotFound` | `E.Load.Version.021` | a requested `@version` is not present |
