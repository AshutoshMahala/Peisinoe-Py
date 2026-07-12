# Reference: the `.prompt` package format

Exact accepted keys, types, and rules for `peisinoe_tools.storage`. Unknown
keys are errors everywhere — there are no silently-ignored fields
(enforced by `tests/storage/test_strict_schema.py`).

## Package discovery

`load(folder)` scans the top level of a `.prompt` folder:

| Entry | Becomes | Name |
|---|---|---|
| `<stem>.assembly.yaml` | an assembly | file stem, unless the file declares `name:` |
| `<stem>.md` | a unit (bare form) | file stem, unless front-matter declares `name:` |
| `<dir>/unit.yaml` | a unit (manifest form) | dir name, unless the manifest declares `name:` |
| `<dir>/index.md` | a unit (folder form; used only when no `unit.yaml`) | dir name, unless front-matter declares `name:` |
| `index.yaml` | package infrastructure (below) | — |
| entries starting with `.` or `_` | skipped | — |

The **declared name is the unit's only name**: it is the package address
(`pkg.unit(name)`, `unit:` references) *and* the identity name that enters its
hashes. Units and assemblies are two separate namespaces indexed by
**(name, version)**; a duplicate (name, version) within a namespace is an
error. Discovery reads only name/version metadata eagerly; unit bodies compile
lazily on first access.

## Lexical rules

| Thing | Rule |
|---|---|
| unit / assembly / part names, roles | `[A-Za-z_][A-Za-z0-9_.-]*` (no spaces; dots allowed: `functions.get_weather`) |
| `version:` labels | `[A-Za-z0-9_][A-Za-z0-9_.-]*` (leading digit allowed: `2`, `1.2.3`; opaque — never ordered or parsed) |
| reference hashes | 8–64 lowercase hex chars (a prefix of a `full_version()` digest) |

## Addressing (load-time only; never written into files)

```text
ref := name ( '@' version )? ( '#' hash )?
```

| Form | Meaning |
|---|---|
| `name` | the unit/assembly; an error listing versions if several coexist (no implicit "latest") |
| `name@version` | select that version |
| `name#hash` | load by name, then **verify** `full_version()` starts with `hash` — `#` never selects |
| `name@version#hash` | select, then verify |

Python equivalents: `pkg.unit(ref)`, `pkg.unit(name, version=..., sha=...)`,
`pkg.assembly(...)`, `pkg[ref]`, `pkg.versions(name)`. Giving a component both
in the ref string and as a kwarg is an error. Hashes are computed, never
written into files; a `version:` label is authored, mutable, and unhashed.

## Front-matter (bare `.md` and `index.md` units)

Optional; a file whose **first line** is `---` has front-matter (a leading
blank line makes the whole file body; a never-closed block is an error).
Allowed keys:

| Key | Type | Meaning |
|---|---|---|
| `name` | str | identity + address override (default: file/folder stem). Required whenever `version:` is set |
| `version` | str or int | human version label (int is coerced to str; bool/float are errors — quote them) |
| `tags` | list of str | opaque labels for eval targeting; never hashed |
| `params` | mapping (below) | the **complete declared signature**; scopes substitution — declared names are holes, any other `{{token}}` is literal. `params: {}` = fully literal file. Absent ⇒ inferred from `{{...}}` (each a required str) |
| `markers` | mapping str → str/int/bool | opaque metadata; never hashed, never interpreted |

## `params` (same schema in front-matter, `unit.yaml`, and assembly manifests)

`params:` is a mapping keyed by param name. Each value is YAML null (= a
required str) or a mapping. **Only null means empty**: a present-but-falsy
value (`false`, `0`, `""`, `[]`) is a shape error, for `params:` itself and
for each entry. The same rule applies to `imports:` in `index.yaml`.

| Key | Type | Rules |
|---|---|---|
| `type` | one of `str`, `int`, `blob`, `ref` | closed vocabulary; anything else is an error. `type` controls default coercion and, in Markdown front-matter, binary-hole compilation (below). Core params are **value-driven**: declared types are not enforced against runtime inputs — `type: int` does not reject a string at `resolve()`, and a `ref`-declared hole accepts a `Blob`. `unit.yaml` places binaries explicitly with `input:` |
| `default` | str or int | coerced per `type` (bools rejected — quote `on`/`off`); **forbidden for `blob`/`ref`** |
| `sensitive` | bool | taints the bound value; never hashed |

**Binary placement in a bare `.md`:** a physical line whose content (after
horizontal whitespace) is exactly `{{param}}`, where `param` is declared
`blob`/`ref`, compiles to an `Input` hole. Inner spaces are allowed
(`{{ param }}`). The hole line and its own newline are consumed; all other
text, blank lines included, is verbatim. An *inline* occurrence of a
binary-typed param in text is a load error. Code fences are not syntax-aware
(same as scalar substitution). Markdown `![alt](path)` embeds compile to
inline `Blob`s and may not share a line with a hole.

## `unit.yaml` (manifest units)

Top-level keys: `name`, `version`, `joiner` (str, default `"\n\n"`), `params`
(above), `markers`, `sections` (non-empty list). Each section is a mapping
with a required non-empty `name` plus exactly one content form:

| Form | Keys | Compiles to |
|---|---|---|
| include | `include: <relative path>` | `Static` of the file's parts (its front-matter supplies `tags`; substitution scopes against the *including* unit's signature) |
| text | `text: <str>`, optional `raw: true`, `tags` | `Static(Text)` |
| blob | `blob: {file: <relative path>, media_type?: <str>}`, `tags` | `Static(Blob)` (bytes read at load) |
| ref | `ref: {media_type: <str>, uri: <str>, fingerprint?: <str>}`, `tags` | `Static(Ref)` — the loader requires `fingerprint` to be exactly 64 lowercase hex chars (SHA-256 of the referenced bytes); omitted ⇒ the unit cannot be hashed until one is supplied |
| input | `input: <param name>`, `tags` | `Static(Input)` — a typed hole |
| select | `type: Select`, `on: <param>`, `cases: {key: section-or-path}`, `default?: <key>`, `tags` | `Select` (a case path is shorthand for an include; case keys are coerced to str; bool keys are errors — quote them) |
| arrange | `type: Arrange`, `on: <param>`, `items: {key: section-or-path}`, `tags` | `Arrange` |
| unit ref | `unit: <name>`, `bind?: {param: value}`, `tags` | `Child` — composes another unit from the same package by name |

Relative paths are confined to the unit's folder (no `..`, no absolute paths).

## `<name>.assembly.yaml`

Top-level keys: `name`, `version`, `params`, `markers`, `parts` (non-empty
list). A part is `{name, unit, bind?, role?, markers?}`:

| Key | Rules |
|---|---|
| `name` | part identifier (lexical rule above); not a role |
| `unit` | a unit name in this package (or an import name) |
| `bind` | mapping param → `"{{placeholder}}"` (forwards an assembly input, binaries intact when the string is exactly one placeholder) or a literal string |
| `role` | optional label; must be a base role (`system`, `developer`, `user`, `assistant`, `tool`) or declared in `index.yaml` `roles:` |
| `markers` | opaque; transported to the materialized `Message.markers` |

An assembly's **inputs are inferred from its binds**; `params:` only annotates
them (defaults, `sensitive`, `type`). A declared param no bind references is
an error.

## `index.yaml` (optional package infrastructure)

| Key | Type | Meaning |
|---|---|---|
| `name` | str | package name override (default: folder name) |
| `roles` | list of str | extends the base role vocabulary |
| `imports` | mapping (below) | cross-package unit reuse |

An import is exactly `{from, unit}`:

```yaml
imports:
  Disclaimer:                # local name (may not collide with a local unit)
    from: ../legal.prompt    # another .prompt package, relative to this one
    unit: disclaimer@v2      # its unit name; @version selects
```

Imports carry **no hash** (`pin:`/`version:` keys and `#` in `unit:` are
errors — hashes are computed, never written; verify at a call site with
`pkg.unit("Disclaimer#<hash>")` or in CI). Import chains resolve lazily and
**transitive imports are supported**; a cycle in the reached unit dependency
graph — across packages included — raises `CircularReference`.

## Versioned units and assemblies

Versions coexist as sibling files/folders with distinct filesystem stems that
declare the same `name:` and different `version:` labels. A bare lookup with
several versions is an error listing them. Identical content under two
versions hashes identically — the version label never enters any hash.
