# Changelog

Notable changes to Peisinoe. Format loosely follows
[Keep a Changelog](https://keepachangelog.com). Versioning follows SemVer;
during 0.x, public APIs may change between minor releases — hash
compatibility is governed separately (see *Compatibility* below).

## Unreleased

No hash changes.

### Added

- **Stand-ins** — a `StandIns` table hides sensitive text from a model: `hide`
  puts tokens in messages, `find` looks for copies of known values, and
  `uses`/`restore` put values back in a tool call's arguments. A sensitive part
  that is not text raises `NoStandIn` (`E.Materialize.StandIn.009`).
- **Marked spans** — `sensitive(text, spans=[(start, end), …])` marks parts of a
  text value, so a key inside a message is masked and the message is not. A span
  that does not fit raises `InvalidSpan` (`E.Resolve.Span.003`).

### Fixed

- `NoCaseMatched` and `UnknownArrangeKey` no longer show a sensitive value in
  their message.
- `repr` of a `Segment` (and so of the resolved tree) and of a `Sensitive` no
  longer shows a sensitive value.
- `Equals` no longer passes when the output has the expected text and also a
  part that is not text.

## 0.1.0 — 2026-07-11

First release, organized into three layers. The tools layers depend on the
core; the core does not depend on them:

### `peisinoe_core` — composition + identity (zero dependencies)

- **Typed parts** — `Text`, `Blob` (inline bytes), `Ref` (external bytes by
  reference, hashed by fingerprint, loaded lazily), `Input` (a typed hole).
- **Units and assemblies** — `Unit(params, sections)` with `Static` / `Select` /
  `Arrange` / `Child` sections; `Assembly(messages)` for multi-part prompts with
  an extensible role vocabulary (`system`/`developer`/`user`/`assistant`/`tool`
  base); scoped `{{placeholder}}` substitution (declared params are holes,
  undeclared tokens are literal).
- **Two-hash identity** — `structure_hash` (the variant; values excluded),
  `instance_hash` (values included), `full_version()` (the whole template
  space). Defined by a canonical encoding and locked by golden vectors
  (`testvectors/core.json`, `HASHSPEC = 1`) so other implementations can
  reproduce them.
- **Multimodal inputs** — a binary (`Blob`/`Ref`) fills an `Input` hole; an
  **ordered list of binaries** fills one hole as N parts (variadic — "up to
  N reference images" is one param). 1-vs-N values share `structure_hash`; count,
  order, and content are instance data. (Static typing accepts the documented
  list spelling via the `InputValue` alias.)
- **Redaction** — `Param(sensitive=True)` / `sensitive(value)` taint values
  per-span through substitution, binds, and binary sequences; `get_safe()`
  masks, `get_raw()` is the deliberate exposure.
- **Serialization** — `to_dict`/`from_dict` (schema 1) for units, assemblies,
  and resolved prompts; the artifact is a portable representation intended as
  the cross-language boundary.
- **Observability** — resolve/materialize event stream (`BranchSelected`,
  `ContentLoaded`, …) via a bring-your-own `Observer`.
- **Structured diagnostics** — core failures carry namespaced WDP codes,
  human-readable messages, optional locations, and structured fields for
  programmatic classification. Eval planning returns coded warnings as values.

### `peisinoe_tools.evals` — structure-aware evals (zero dependencies)

- Target specs at **tags** (intent), not positions; enumerate the reachable
  variant space; report **branch coverage** — "did my evals exercise the `pro`
  branch?" is a first-class question.
- Datasets crossing or pinning the variant space; scoring of observed output
  (`Contains`, `Regex`, BYO scorers); repeats/aggregation; run records carry
  the identity pair; caching.
- Bring-your-own `Model` protocol — the layer never routes, streams, or ships
  a provider adapter.

### `peisinoe_tools.storage` — author prompts as files (optional `[storage]` extra)

- **`.prompt` packages** loaded by name: `load(folder)[assembly]` /
  `.unit(name)` — never a file path. Units in three forms: a bare `.md` *is* a
  unit; a folder with `index.md`; a folder with `unit.yaml` (branching,
  composition). Assemblies are `*.assembly.yaml`.
- **The governing invariant**: a loaded prompt is identity-identical to the
  hand-built one (`loaded.full_version() == hand_built.full_version()`) —
  the loader is a compiler.
- **Typed binary holes in plain Markdown** — a standalone-line `{{param}}`
  declared `type: blob`/`ref` compiles to an `Input` hole; inline binary
  placement is a load-time coded error. `type:` is a closed vocabulary
  (`str`/`int`/`blob`/`ref`).
- **Versions as addressing** — optional `version:` label on units and
  assemblies (opaque; no semver, no ordering, no implicit latest); versions
  coexist as sibling files sharing a declared `name:`;
  `pkg.unit("greet@v1")` selects, `#hash` **verifies** (never selects).
  Hashes are computed, **never written into files**.
- **Cross-package imports** (`index.yaml`: `{from, unit}`, optionally
  `unit: name@version`) with cycle detection; markers (opaque, unhashed
  key–value metadata transported to `Message.markers`); deterministic YAML
  coercion that avoids implicit-boolean surprises such as `no`, `on`, and
  `NO`; coded `peisinoe:E.Load.*` diagnostics.

### Examples

- `examples/storage/` — three packages smallest-first: `image_edit.prompt`
  (a single multimodal Markdown file), `flux_edit.prompt` (multi-reference
  edit: named holes + variadic gallery + a PDF slot), `readme.prompt` (a
  README-inspired package). Storage examples are exercised by
  `tests/test_examples.py` when the suite runs with PyYAML installed.
- `examples/integrations/` — bring-your-own-model adapters (Anthropic SDK,
  OpenAI-compatible, MLX, mflux/FLUX.2 image editing). The mflux example
  runs the multimodal feed end-to-end against a local image-editing model;
  `observability_logging.py` bridges observer events and diagnostics to an
  application-owned logger without requiring a model.

### Compatibility contract (applies from this release)

- **Hashing** is locked by golden vectors; any intentional change bumps
  `HASHSPEC` and opens a disjoint hash namespace. Additive encoding shapes do
  not bump it (existing hashes stay byte-identical).
- **Artifacts** (schema 1) evolve additively; older readers fail loudly on
  unknown tags and unsupported schema versions rather than interpreting them
  silently.
- **Diagnostics** may grow by adding new codes, but an existing code is not
  reassigned to a different meaning. Consumers should handle unknown codes.

### Known limitations

- `Package` is not thread-safe (mutable memo caches).
- There is no author/CI-time lint pass for unused params, undeclared tokens,
  and similar checks; `load()` remains lazy.
- Some core constructor errors are bare `ValueError`s rather than coded
  diagnostics.
- Binary holes inside `include:`d files are not supported (the including
  unit's `input:` sections cover the case); a binary hole requires at least
  one value.
- Validated on one platform (macOS/CPython); vectors exist precisely so other
  implementations can check themselves.
