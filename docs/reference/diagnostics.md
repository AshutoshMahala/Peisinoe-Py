# Reference: diagnostics

Peisinoe reports problems as structured diagnostics. Every code has the form:

```text
<namespace>:<Severity>.<Component>.<Primary>.<Sequence>
```

The namespace is always `peisinoe`, so codes read
`peisinoe:E.Resolve.Input.001` or `peisinoe:W.Plan.Target.003`. Match
programmatically by code; catch errors by class.

## Severities

The severity set is closed (`E W C B S H K I T`); Peisinoe currently emits
**two** of them:

| Severity | Meaning | How it reaches you |
|---|---|---|
| `E` | error — the operation failed | **raised** as a `PeisinoeError` / `StorageError` subclass; the exception's `.diagnostic` carries the code, message, optional section path, and structured fields |
| `W` | warning — the operation succeeded, but something is suspect | **returned as a value**, never raised — e.g. `plan(...)` returns its warnings on `EvalPlan.warnings` |

Base exception classes (`PeisinoeError`, `BuildError`, `ResolveError`,
`MaterializeError`, `HashError`, `StorageError`) are groupings for `except`
clauses and carry no code themselves.

Known gap (0.1.0): some *construction invariants* (empty section names,
zero-part sections) still raise bare `ValueError` — a sweep to coded
diagnostics is queued.

## Components

The component names the **stage** that reported the problem:

| Component | Stage |
|---|---|
| `Build` | constructing a `Unit`/`Assembly` in Python — validation at object creation |
| `Resolve` | applying inputs: binding, branch selection, filling holes, substitution |
| `Materialize` | producing messages: loading `Ref` bytes, rendering text |
| `Hash` | computing identities |
| `Serialize` | reading/writing artifacts (`to_dict`/`from_dict`) |
| `Load` | compiling `.prompt` files into core objects (the storage loader) |
| `Plan` | eval planning (targeting) |

## Primaries

The primary names the **subject** of the diagnostic within that stage:

| Component | Primary | Subject |
|---|---|---|
| `Build` | `Input` | a param declaration (e.g. duplicate names) |
| `Build` | `Section` | a section (duplicates; aggregated construction problems) |
| `Build` | `Placeholder` | an explicit structural reference to an undeclared param |
| `Build` | `Bind` | a `Child`/part bind's coverage of the target unit's params |
| `Build` | `Default` | a `Select` default that names no case |
| `Build` | `Unit` | unit-level structure (e.g. a unit containing itself) |
| `Build` | `Marker` | a `markers:` key or value |
| `Resolve` | `Input` | a supplied input value (missing, unknown, wrong shape) |
| `Resolve` | `Placeholder` | a hole/bind at resolve time (unbound; non-scalar in text) |
| `Resolve` | `Select` | branch selection (no case matched; bad discriminator or `Arrange` key) |
| `Resolve` | `Bind` | bind resolution (reserved: cycles) |
| `Materialize` | `Content` | loading or rendering content (fetch failure; non-text in `materialize_text`) |
| `Materialize` | `Fingerprint` | loaded bytes vs the declared fingerprint |
| `Hash` | `Content` | content that cannot be hashed (a `Ref` without a fingerprint) |
| `Serialize` | `Data` | a malformed artifact |
| `Serialize` | `Kind` | an unknown artifact tag |
| `Load` | `Manifest` | a manifest/front-matter file (shape, unknown keys, coercion) |
| `Load` | `Path` | a file path (absolute, or containing `..`) |
| `Load` | `File` | a referenced content file |
| `Load` | `Bundle` | a folder that is not a valid unit |
| `Load` | `Kind` | a section kind key |
| `Load` | `Content` | a `blob:`/`ref:` spec, or a binary param placed inline in text |
| `Load` | `Unit` | unit lookup and uniqueness (not found; duplicates; cycles) |
| `Load` | `Import` | a cross-package import |
| `Load` | `Name` | the lexical rule for names and roles |
| `Load` | `Role` | a part's role vs the package vocabulary |
| `Load` | `Ref` | a `name@version#hash` reference (malformed; hash mismatch) |
| `Load` | `Version` | version selection (ambiguous; not found) |
| `Plan` | `Target` | an eval target (unknown tag; unreachable) |

## Sequence vocabulary

The last three digits are a reserved vocabulary. Sequences used by Peisinoe:

| Sequence | Name | Meaning as Peisinoe uses it |
|---|---|---|
| `001` | MISSING | a required thing was not supplied |
| `002` | MISMATCH | a value does not match what was resolved/declared |
| `003` | INVALID | a malformed value or shape |
| `007` | DUPLICATE | two things share one name/identity |
| `008` | DENIED | a disallowed operation (e.g. a path escaping its root) |
| `009` | UNSUPPORTED | a valid thing in an unsupported place |
| `021` | NOT_FOUND | a reference names nothing |
| `023` | CONFLICT | ambiguity between coexisting things |
| `025` | CORRUPTED | content does not match its declared fingerprint |
| `027` | UNAVAILABLE | a required dependency/backend is absent |
| `028` | UNREACHABLE | a target matches nothing reachable |
| `031` | — (project-specific) | a cycle |
| `032` | — (project-specific) | several problems aggregated into one report |

## Errors (`E`) — core (`peisinoe_core.errors`)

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
| `InvalidSpan` | `E.Resolve.Span.003` | a sensitive span does not fit the value it marks (outside it, not a pair of ints, or on a value that is not text) |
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
| `NoStandIn` | `E.Materialize.StandIn.009` | `StandIns.hide()` met a sensitive part that is not text |
| `SerializationError` | `E.Serialize.Data.003` | an artifact could not be (de)serialized |
| `UnknownKind` | `E.Serialize.Kind.009` | an artifact carries an unknown tag (often: produced by a newer Peisinoe — upgrade the reader or regenerate) |

## Errors (`E`) — storage loader (`peisinoe_tools.storage.errors`)

| Class | Code | Raised when |
|---|---|---|
| `ParserUnavailable` | `E.Load.Manifest.027` | no `parse=` given and PyYAML is not installed |
| `ManifestError` | `E.Load.Manifest.003` | a malformed manifest (shape, unknown keys, params, coercion) |
| `FrontMatterError` | `E.Load.Manifest.003` | a malformed front-matter block |
| `FileMissing` | `E.Load.File.001` | a referenced content file is absent |
| `PathEscape` | `E.Load.Path.008` | a path is absolute, contains `..`, or escapes the bundle root |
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

## Warnings (`W`) — eval planning (`peisinoe_tools.evals`)

Returned on `EvalPlan.warnings` as `Diagnostic` values; never raised.

| Code | Returned when |
|---|---|
| `peisinoe:W.Plan.Target.003` | a target tag is used by no block (with a did-you-mean suggestion) |
| `peisinoe:W.Plan.Target.028` | a target matches zero reachable configs under the declared domains |

## Connecting your logging / telemetry system

Peisinoe ships no logger and never imports a telemetry SDK. Bridge your own
system (stdlib `logging`, OpenTelemetry, Langfuse, …) at three hooks:

1. **Observer events** — pass `observer=` to `resolve()`/`materialize()` and
   receive structured events (`ResolveBegan`, `BranchSelected`, `Resolved`
   carrying the **structure hash**, `ContentLoaded`, `Materialized`). Events
   never carry content bytes, input values, or the instance hash — if you
   want exact-instance correlation, record `result.instance_hash` yourself,
   deliberately: it correlates exact input values, so treat it as more
   sensitive than the structure hash.
2. **Raised diagnostics** — every error's `.diagnostic`: `str(d.code)` is the
   stable event id, `d.code.severity` maps to the log level, `d.fields` /
   `d.section_path` are structured attributes.
3. **Returned warnings** — `EvalPlan.warnings`.

A runnable bridge to Python's `logging` (with the OpenTelemetry mapping
described in its docstring) is in
[`examples/integrations/observability_logging.py`](../../examples/integrations/observability_logging.py).
