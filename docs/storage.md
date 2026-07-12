# Storage

`peisinoe_tools.storage` lets you **author prompts as files** and **load them by
name**. The loader is just a *compiler*: it turns a folder of files into the same
`peisinoe_core` objects you'd build in Python — with the **same identity**
(`loaded.full_version() == built.full_version()`). So everything in
[core.md](core.md) and [evals.md](evals.md) applies unchanged to loaded prompts.

You point at a package **once**; after that application code addresses
**assemblies and units by name** — file paths and YAML parsing stay inside
the loader.

Opt-in: `pip install -e ".[storage]"` (adds a YAML parser) or bring your own with
`load(path, parse=...)`. The `core`/`evals` layers stay dependency-free.

---

## Getting started

A **package** is a `.prompt` folder holding **assemblies** (`*.assembly.yaml`) and
**units** (files/folders):

```text
support.prompt/
├── triage.assembly.yaml       # an assembly, named "triage"
├── system/unit.yaml         # a unit, named "system"
└── user_message.md          # a unit, named "user_message"
```

```python
from peisinoe_tools.storage import load

pkg = load("support.prompt")                 # point at the folder once
prompt = pkg["triage"]                        # an Assembly, by name
r = prompt.resolve({"tier": "pro", "question": "reset my password?"})
r.materialize()                               # role-tagged Messages of typed Parts
```

`pkg[name]` → an `Assembly`; `pkg.unit(name)` → a `Unit`; `pkg.assemblies()` /
`pkg.units()` list what's there.

For a guided end-to-end walk (build in Python → author on disk → verify the
identities match), see the [tutorial](tutorial.md).

---

## Concepts

### Units — three forms, one result

A **unit** is a reusable piece of prompt content. It compiles to a
`peisinoe_core.Unit`; how much file structure you use is up to the content:

| Form | On disk | Use when |
|---|---|---|
| **Bare file** | `greeting.md` | plain text (± `{{placeholders}}`); the file *is* the unit |
| **Folder + `index.md`** | `greeting/index.md` (+ `assets/`) | text with private assets, no branching |
| **Folder + `unit.yaml`** | `greeting/unit.yaml` (+ content) | params, branching, holes, or composing other units |

A Markdown file becomes one section whose parts follow document order; an
`![alt](path)` embed becomes a `Blob` (bytes read from `path`). Optional YAML
**front-matter** carries block metadata — `tags`, `name` — and, when the file
*is* the unit, `params`: the **complete declared signature** (same schema as
`unit.yaml`). The signature **scopes substitution**: only declared names are
holes; any other `{{…}}` token is *literal content*. So `params: {}` means "no
holes" — a fully literal file (there is no `raw` key), and L1 files get
defaults/types without a folder. Absent ⇒ params are inferred from `{{…}}`
(every token a required str), as before:

```markdown
---
params:
  name:                 # required str
  tier:
    default: free       # a default — without graduating to unit.yaml
tags: [safety]
---
Hello {{name}}, priority help for the {{tier}} tier.
```

`type:` is a **closed vocabulary** — `str`, `int`, `blob`, `ref` (anything else
is an error). `blob`/`ref` are *placement directives*: a **standalone line**
holding just `{{that_param}}` compiles to a typed `Input` hole (binary content
goes there); an *inline* occurrence of a binary param is a load error, because
bytes can never splice into text. Scalars and undeclared tokens behave exactly
as above.

### Assemblies — one deployable prompt

An **assembly** (`<name>.assembly.yaml`) is one deployable prompt — typically
one model call; a role-less document works too: an ordered list of **parts**, each a `{ name, unit, bind?, role?,
markers? }`. The part `name` is just an **identifier**; `role` is a *separate,
optional* label — the message role. Roles are an **extensible enum**: the base set
is `system` / `developer` / `user` / `assistant` / `tool`, and a package adds its
own in `index.yaml` (`roles:`); a part with no `role` is a **role-less** message
(a plain document). An assembly may declare `params:` (same schema as units) —
but note the semantics: **an assembly's input set is always inferred from its
binds; `params:` only annotates those inputs** (a `default` — needed because a
bind like `mode: "{{mode}}"` re-exposes `mode` as required even when the unit
declared a default — plus `sensitive` taint and `type` hints at the boundary the
caller sees). It is never a signature declaration, and omitting it changes
nothing. `load(...)[name]` returns a `peisinoe_core.Assembly`, ready to
`.resolve(inputs).materialize()`.

**Markers** — `markers:` on an assembly, a part, or a unit (front-matter or
`unit.yaml`) is an opaque `key: scalar` metadata channel: **never hashed, never
interpreted by Peisinoe**. Part markers ride through to the materialized
`Message.markers`, so *your* adapter can act on them (e.g. the Anthropic example
adapter maps `cache: breakpoint` to a `cache_control` block — that convention is
the adapter's, not the library's). `tags` remain the separate, list-of-strings
channel for eval targeting.

**Names and roles** share one lexical rule: `[A-Za-z_][A-Za-z0-9_.-]*`
(no spaces; dotted labels like `functions.get_weather` are fine).

**Conventional labels** (non-normative — adapters translate to each wire):

| Label | Convention | Typical adapter routing |
|---|---|---|
| `system` | standing instructions | Anthropic top-level `system`; OpenAI `developer`/`system` message; Gemini `systemInstruction` |
| `developer` | app-author instructions (OpenAI hierarchy) | OpenAI `developer`; elsewhere → system-equivalent |
| `user` / `assistant` | chat turns (incl. few-shot) | chat `messages` |
| `tool` | tool results (authored examples) | provider tool-result shape |
| `prompt` / `negative` | generation content / negative prompt | diffusion `prompt` / `negative_prompt` |
| `references` | reference media | multi-reference channels of image/video models |
| `response_schema` | output JSON schema (authored, hashed) | provider config channel (`response_format` / `output_config.format` / `responseSchema`) |

### Packages and boundaries

A `.prompt` folder is a **self-contained boundary**: its assemblies and units live
together and its units are shared *within* it. Put **related** prompts (that share
units) in one `.prompt` folder; put **unrelated** ones in **separate** `.prompt`
folders under a workspace of your choosing.

Discovery inside a package: `*.assembly.yaml` → assemblies; `.md` files and folders
with `unit.yaml`/`index.md` → units (unique names); `_`-prefixed names and
`index.yaml` are skipped.

### One name

A unit's name defaults to its file/folder stem; a `unit.yaml` or front-matter
`name:` overrides it. Whichever wins is the unit's **only** name: it is what
`pkg.unit(...)` and `unit:`/part references address, *and* the identity name
that participates in its hashes. (The override exists so the filename can
differ — e.g. versioned siblings, below — without the filename leaking into
the hash.)

---

## How-to

### Write a `unit.yaml`

Two things: the unit's **signature** and its ordered **sections**.

```yaml
name: system                 # optional (default: folder name)
params:                      # a mapping keyed by name
  tier:
    type: str
    default: free            # defaults live at the unit level
  screenshot:
    type: blob
    sensitive: true          # taint (never hashed)
sections:                    # an ordered list (order is significant)
  - name: base
    include: base.md         # Text from a file (tags come from its front-matter)
  - name: rules
    type: Select             # branch on a param
    on: tier
    cases:
      free: tiers/free.md
      pro:  tiers/pro.md
    default: free
  - name: shot
    input: screenshot        # a typed hole the caller fills
  - name: disc
    unit: disclaimer         # compose another unit (by name) + bind its params
    bind: { region: "{{region}}" }
  - name: closing
    text: "Ask if unclear."  # inline literal
    tags: [closing]
```

Section kinds: `include` / `text` (+`raw`) / `blob` / `ref` / `input` for leaves;
`type: Select` / `type: Arrange` for branches (a case value is a path — shorthand
for `include` — or a nested section); `unit:` (+ optional `bind:`) to compose
another unit. Every section has a `name`. Referencing a unit reads the same in a
section and in an assembly part — a flat `unit:`.

> Quote YAML's magic words when you mean the string: a `Select` case key
> `"on"`/`"off"` (or `default: "off"`) — unquoted, YAML reads them as booleans.

### Wire an assembly

```yaml
# support.prompt/triage.assembly.yaml
name: triage
parts:
  - name: system
    unit: system              # a unit in this package (or an import)
    bind:
      tier: "{{tier}}"        # {{…}} references the assembly's inputs
      region: "{{region}}"
  - name: user
    unit: user_message
    bind:
      question: "{{question}}"
```

### Feed binaries: typed holes and lists

A bare `.md` places binary content with a standalone-line hole; a `blob`/`ref`
param accepts **one value or an ordered list** (variadic — a model's "up to
N reference images" is one param):

```markdown
---
params:
  refs:
    type: blob
---
Style references, in priority order:

{{refs}}
```

```python
unit = pkg.unit("style_gallery")
r1 = unit.resolve({"refs": [img_a]})
r3 = unit.resolve({"refs": [img_a, img_b, img_c]})
r1.structure_hash == r3.structure_hash   # True — 1-vs-N is one variant
r1.instance_hash == r3.instance_hash     # False — count/order/content are instance data
```

The list's **order is hashed** ("the first image" means something); duplicates
are legal; `Blob` and `Ref` can mix; `Ref` leaves stay lazy (`Deferred`) and
hash by fingerprint without loading bytes. Named positions with *distinct*
meanings (subject vs scene) should stay **separate named params** — the list
is for homogeneous "N of a kind". In `unit.yaml`, place binaries with explicit
`input:` sections as before. (Str lists remain `Arrange` key selections; `[]`
keeps that meaning, so a variadic hole needs at least one value.)

### Version a unit or assembly

`version:` is an optional, **human-readable** label — `v1`, `2`, `1.2.3`,
`2026-07` are all fine; the library never parses, orders, or compares them (no
semver, no "latest"). Versions coexist as sibling files with distinct
filenames sharing one declared `name:` (required whenever `version:` is set):

```markdown
<!-- greet_v1.md -->            <!-- greet_v2.md -->
---                             ---
name: greet                     name: greet
version: v1                     version: v2
---                             ---
```

Works the same in `unit.yaml` and `*.assembly.yaml`. Quote ambiguous scalars
(`version: "1.20"`, `version: "on"`) — bare floats/bools are rejected.

Address a version with `@`, verify content with `#`:

```python
pkg.unit("greet@v1")                    # select a version
pkg.unit("greet")                       # error if several versions exist (lists them)
pkg.versions("greet")                   # -> ('v1', 'v2')
pkg.unit("greet@v1#f3a9c1d2")           # select, then VERIFY full_version()
pkg.unit("greet", version="v1", sha="f3a9c1d2")  # same, as kwargs
pkg["edit@v2"]                          # assemblies: same grammar
```

Three rules keep this honest:

- **`version:` is not hashed** — it's a human claim *about* content; the hash
  *is* the content. Identical bodies under different versions hash identically.
- **`#hash` verifies, never selects** — it checks that what the name resolved
  to is the content you expect (`full_version()`, 8+ hex prefix ok); a mismatch
  is a coded error. It never looks anything up.
- **Hashes are computed, never written into files.** `@`/`#` exist only in
  calls; no file key ever stores a hash (git already records the tree). If you
  paste a ref into YAML, mind the comment trap: `greet#8f94` is one scalar, but
  `greet #8f94` (with a space) silently truncates at the `#`.

### Import a unit from another package

Reuse a unit from *another* package via `index.yaml`:

```yaml
# support.prompt/index.yaml
roles: [prompt, negative]      # optional: extend the base role vocabulary
imports:
  Disclaimer:
    from: ../_lib.prompt         # another .prompt package
    unit: disclaimer             # or disclaimer@v2 to select a version
```

A `unit:`/part that references `Disclaimer` then resolves to the imported unit; a
missing package/unit is an error. Imports carry **no written hash** — hashes are
computed, never written into files (git already records the whole tree; a written
hash would cascade a hand-edit into every importer on every upstream change). A
consumer who needs a content assertion makes it at the call site:

```python
pkg.unit("Disclaimer#f3a9c1d2")   # verify full_version() (8+ hex prefix ok)
```

---

## Reference

- **Entry:** `load(path, *, parse=None) -> Package`; `pkg[name]` / `pkg.unit(name)`.
- **Low-level:** `load_unit(path, *, parse=None) -> Unit` — a single unit from a
  path (for tests and the trivial one-file case); prefer `load(...)`.
- **[Package format](reference/storage-schema.md)** — exact accepted keys,
  types, lexical rules, and the addressing grammar, as tables.
- **[Diagnostics](reference/diagnostics.md)** — every `peisinoe:E.Load.*`
  code, plus the WDP format and severities. Validation the core owns (bind coverage, missing fingerprints,
  cycles) surfaces from the core with `E.Build.*` / `E.Resolve.*` codes.
- **[Compatibility contract](reference/compatibility.md)** — hashing and
  artifact stability rules.
