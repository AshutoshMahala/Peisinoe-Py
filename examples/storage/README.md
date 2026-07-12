# Storage examples

Three packages, smallest first:

- **`image_edit.prompt/`** — the minimal multimodal prompt: a single `.md`
  file with a scalar hole (`{{instruction}}`) and a typed binary hole
  (`{{image}}`). Run it against a real model with
  `python examples/integrations/image_edit_mflux.py --image cat.png
  --prompt "turn the cat into a tiger"`.
- **`flux_edit.prompt/`** — a FLUX.2-style multi-reference edit: named
  binary holes (`subject`/`scene`), a **variadic** gallery (one hole, fed a
  list — 1 vs N references is the *same* `structure_hash`), a brand-brief PDF
  slot, and role labels an adapter maps to its backend.
  `flux_edit_multimodal.py` shows the feed without a model;
  `../integrations/flux_edit_mflux.py` runs it for real (a FLUX.2 Klein run
  puts the subject, in the scene, in the `{{style}}` — try it).
- **`readme.prompt/`** — a **README-inspired package** (a snapshot of an
  earlier revision of this project's README, kept as a stable fixture — not
  synchronized with the current document): the comprehensive tour of the
  storage layer, detailed below.

## The README-inspired package

If you want to see how authoring prompts as files actually feels, start here.

```bash
pip install -e ".[dev,storage]"                 # the loader's YAML parser (or bring your own)
python examples/storage/readme_as_a_prompt.py
```

## What it demonstrates

- **All three unit forms** in one package:
  - bare `.md` files (`title_section.md`, `question.md` — the file *is* the unit;
    `{{placeholders}}` inferred),
  - `.md` with **front-matter `params:`** (`audience_note.md` — a declared
    signature with a default; **scoped substitution**: declared names are holes,
    undeclared `{{tokens}}` stay literal),
  - folders with **`unit.yaml`** (`docs_section/` — a `Select` branch;
    `readme/` — composition via flat `unit:` references + `bind`).
- **One content, two deployments**:
  - `identity.assembly.yaml` — a **role-less document**: one message, the whole
    README (a prompt doesn't have to be a chat),
  - `ask.assembly.yaml` — a **chat feed**: the same `readme` unit as the `system`
    context plus a `user` question (roles are optional labels on parts).
- **Branch = identity**: the `mode` param picks "when to use" vs "when *not* to
  use"; the two resolutions get **different `structure_hash`es** — each variant is
  attributable.
- **Loading by name**: `load(folder)` once, then `pkg["identity"]`,
  `pkg.unit("audience_note")` — never a file path.

## The package at a glance

```text
readme.prompt/
├── identity.assembly.yaml     # assembly: the document (one role-less message)
├── ask.assembly.yaml          # assembly: chat (system context + user question)
├── readme/unit.yaml         # the document: 5 ordered sections, composed by name
├── docs_section/unit.yaml   # a Select: use/when.md vs won/wont.md, on `mode`
├── audience_note.md         # front-matter params + scoped substitution
├── question.md              # bare unit, inferred `{{question}}`
└── *.md                     # the README's prose, one unit per section
```

Run by `tests/test_examples.py` (anti-rot) when PyYAML is installed.
