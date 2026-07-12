# Peisinoe

**Deterministic, content-addressed prompt composition — with a structure-aware eval layer.**

Peisinoe builds prompts from typed, immutable values — in Python, or authored as
files on disk and **loaded by name** — and gives every resolved prompt a
content hash defined by a canonical encoding, with golden vectors so other
implementations can reproduce it. Because the prompt's
*structure* is explicit, you can enumerate its variants, target evals at them, and
measure which parts your tests actually exercise.

It **produces prompts and scores their outputs.** The core never calls a model;
the eval layer calls a bring-your-own `Model` you pass in and scores what it
returns. Provider execution stays outside the library, so composition and identity
never depend on a provider SDK — and a prompt with a deterministic identity
can be attributed, cached, compared for identity, and targeted by evals. Zero runtime
dependencies.

## The problem

A prompt is usually a string. Fine — until you have many (feature flags, A/B
variants, tiers, few-shot permutations), and then you can't answer:

- *Which exact prompt produced this result?*
- *Did my evals exercise the `pro` branch, or only `free`?*
- *Did "the same eval" change, or just the model?*

Peisinoe answers these by treating a prompt as a **branching program** with a
**content-addressed identity**, not a flat string.

## A taste

Compose a prompt; get its identity:

```python
import peisinoe_core as p

support = p.Unit("support", params=("tier",), sections=(
    p.Static("hi", "Hello!"),
    p.Select("policy", on="tier", cases={
        "free": p.Static("f", "Basic help."),
        "pro":  p.Static("pp", "Priority help.", tags=("safety",)),
    }, default="free"),
))
r = support.resolve({"tier": "pro"})
r.structure_hash   # the variant (values excluded) — your attribution key
r.materialize()    # typed, role-tagged Messages of typed Parts
```

Or author prompts as files and **load them by name** — application code loads
a package once, then addresses assemblies and units by name:

```text
support.prompt/              # a package (a ".prompt" folder)
├── triage.assembly.yaml       # an assembly: named parts wired to units
├── system/unit.yaml         # a unit: params + sections (Select, Child, …)
└── user_message.md          # a unit: a bare Markdown file *is* a unit
```

```python
from peisinoe_tools.storage import load

pkg = load("support.prompt")                      # point at the folder once
prompt = pkg["triage"]                            # get the assembly by name
prompt.resolve({"tier": "pro", "question": "…"}).materialize()
```

A loaded unit compiles to the same identity as the hand-built one
(`loaded.full_version() == built.full_version()`) — the loader is a compiler.

Target an eval at a variant, then see what you missed:

```python
from peisinoe_tools.evals import EvalSpec, Target, Contains, plan, coverage

spec = EvalSpec("mentions_help", Target(all_of=("safety",)), Contains("help"))
pl = plan(support, [spec])
coverage(pl).branches_uncovered   # ('support > policy=free',)  — the free branch is untested
```

## Beyond text

Prompts aren't only text. A single Markdown file can define a complete
**multimodal** prompt — a scalar hole and a typed binary hole:

```markdown
---
params:
  instruction:
  image:
    type: blob
---
{{instruction}}

{{image}}
```

```python
edit = load("image_edit.prompt").unit("edit")
r = edit.resolve({"instruction": "turn the cat into a tiger",
                  "image": p.Blob("image/png", png_bytes)})
```

A binary hole also takes an **ordered list** (`[img_a, img_b, img_c]` — FLUX's
"up to 8 reference images" is one param), and 1-vs-N values is the *same*
`structure_hash`: count, order, and content are instance data.

## Design model

Peisinoe inverts a few common defaults:

- **Prompt as a *program*, not a string** — it branches, and the branch space is
  enumerable.
- **Identity is *content-addressed*; names and versions are addressing** —
  identity is derived from the canonical template or resolved representation,
  not assigned by a label. A `version:` label is a mutable human pointer (like
  a git tag); hashes are computed, **never written into files**.
- **Binary is prompt content, not an attachment** — images, PDFs, and external
  refs fill typed holes and participate in prompt identity and redaction;
  `Ref` values also support deferred loading. A runnable FLUX.2 image-editing
  integration is included in `examples/integrations/`.
- **Target by *intent*, not *position*** — evals point at tags (what a block is
  *about*), not block names (where it *is*).
- **You ask "what did I *cover*?", not just "did it *pass*?"** — because
  branches are explicit, coverage can report which cases an eval plan
  exercised.
- **Record, don't control** — the eval layer scores what a bring-your-own model
  returns; it never drives the model (so it works unchanged with multimodal
  output, agents, even diffusion models).

## When (not) to use it

**Use it** when you have prompt *variation* worth tracking — variants, tiers, A/B
flags, evals you want to target and cover, or a need to attribute results to an
exact prompt.

**It won't** ship a provider adapter, route to providers, stream, or score by
token log-probabilities (a deliberate boundary — it scores observed output, not
model internals). You bring the `Model`; the eval layer calls it and scores what
it returns.

## Documentation

- **[Tutorial](docs/tutorial.md)** — the whole loop end to end in ~15 minutes:
  build a branching prompt, see its identity, author it on disk, target evals,
  and find the branch you missed.
- **[Core](docs/core.md)** — composition and the identity model (typed parts,
  `structure_hash` / `instance_hash`, branching, redaction).
- **[Storage](docs/storage.md)** — author prompts as `.prompt` folders and load
  them by name (`unit.yaml` / `*.assembly.yaml`, params, binary holes, versions,
  imports).
- **[Evals](docs/evals.md)** — targeting by tags, coverage, datasets, scoring.
- **[examples/](examples/)** — runnable scripts: zero-setup library demos
  (`core/`, `evals/`) and real-model integrations (`integrations/`).

## Install (development)

Requires Python 3.11+. Dual-licensed: [MIT](LICENSE-MIT) or
[Apache-2.0](LICENSE-APACHE), at your option. Not yet on PyPI —
install from a checkout:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,storage]"   # ".[storage]" adds the loader's YAML parser (or bring your own)
pytest
ruff check . && mypy peisinoe_core peisinoe_tools
```

Knowledge flows downward only: `peisinoe_core` (zero-dependency composition +
identity), `peisinoe_tools.evals` (the eval layer built on it), and
`peisinoe_tools.storage` (an opt-in loader that compiles `.prompt` folders to the
same core objects). The core stays dependency-free; only `storage` has an optional
extra.

## The name

Peisinoë is one of the Sirens — the singers whose *composed voices* drew sailors
in. A fitting namesake for a library about composing prompts (and, with luck, a
little luring). 🙂

---

*Alpha / reference implementation.* The hashing is locked by golden vectors
(`testvectors/core.json`) for cross-language conformance — regenerate after an
*intentional* hashing change and bump `HASHSPEC`
(`python -m tests.gen_vectors`).
