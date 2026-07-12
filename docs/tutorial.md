# Tutorial: your first prompt package

In this tutorial you will build a small support-bot prompt from nothing to a
tested, on-disk prompt package. Along the way you will see the two things that
make Peisinoe different: every prompt variant has a stable identity, and your
eval suite can be measured against the prompt's branch space.

You will:

1. build a prompt that branches,
2. see its identity (and why there are two hashes),
3. give it message roles,
4. move it to disk as a `.prompt` package and load it back — with the *same* identity,
5. target an eval at one branch, and
6. discover (and fix) the branch your evals missed.

**You need:** Python 3.11+, and the package installed with the storage extra:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[storage]"
```

Every snippet below is complete — you can follow along in a single Python file
or a REPL. About 15 minutes.

---

## 1. Build a prompt that branches

A `Unit` is a complete prompt: declared params and an ordered list of sections.
Ours has three sections, and the middle one branches on `tier`:

```python
import peisinoe_core as p

support = p.Unit("support", params=("tier", "question"), sections=(
    p.Static("greeting", "You are a support assistant."),
    p.Select("policy", on="tier", cases={
        "free": p.Static("free_policy", "Offer basic help."),
        "pro":  p.Static("pro_policy", "Offer priority help. Always mention escalation.",
                         tags=("escalation",)),
    }, default="free"),
    p.Static("task", "Answer this question: {{question}}"),
))
```

Note the `tags=("escalation",)` on the pro policy. Tags say what a block is
*about*; we will use that in step 5 to aim an eval at it.

Resolve it with inputs and materialize the text:

```python
r = support.resolve({"tier": "pro", "question": "How do I reset my password?"})
print(r.materialize_text())
```

```text
You are a support assistant.

Offer priority help. Always mention escalation.

Answer this question: How do I reset my password?
```

## 2. See its identity

A resolved prompt carries two hashes. Print them:

```python
print(r.structure_hash)   # which *variant* — values excluded
print(r.instance_hash)    # this exact filled prompt — values included
```

To see why there are two, resolve twice more and compare:

```python
same_variant = support.resolve({"tier": "pro", "question": "Where is my invoice?"})
other_branch = support.resolve({"tier": "free", "question": "How do I reset my password?"})

same_variant.structure_hash == r.structure_hash   # True  — same branch, different values
same_variant.instance_hash == r.instance_hash     # False — different values
other_branch.structure_hash == r.structure_hash   # False — different branch
```

`structure_hash` answers "which prompt variant produced this result?" —
regardless of what values filled it. `instance_hash` answers "was this the
exact same request?" — a cache key.

The variant space is finite, and you can list it:

```python
for config in support.enumerate_reachable():
    print(config.selections, config.structure_hash[:12])
```

```text
{'support > policy': 'free'} 9aa7f5b9657d
{'support > policy': 'pro'}  59d8a1cb4111
```

Two variants. Hold that thought — it becomes the coverage denominator in step 6.

## 3. Give it roles

A unit has no role; an `Assembly` arranges units into role-tagged messages:

```python
user_msg = p.Unit("user_message", params=("question",), sections=(
    p.Static("q", "{{question}}"),
))

triage = p.Assembly("triage", (
    p.MessageSpec("system", support, {"tier": "{{tier}}", "question": "{{question}}"}),
    p.MessageSpec("user", user_msg, {"question": "{{question}}"}),
))

for m in triage.resolve({"tier": "pro", "question": "How do I reset my password?"}).materialize():
    print(m.role, "=>", m.parts[0])
```

```text
system => Text('You are a support assistant. …')
user   => Text('How do I reset my password?')
```

## 4. Move it to disk — same identity

Prompts that non-engineers review or edit are natural candidates for files.
Create this folder next to your script (the `.prompt` suffix marks it as a package):

```text
support.prompt/
├── triage.assembly.yaml
├── support/
│   ├── unit.yaml
│   └── tiers/
│       ├── free.md
│       └── pro.md
└── user_message.md
```

`support/unit.yaml` — the same unit you built in step 1, declared instead of
constructed:

```yaml
name: support          # the unit's one name: its identity AND its package address
params:
  tier:
    type: str
  question:
    type: str
sections:
  - name: greeting
    text: "You are a support assistant."
  - name: policy
    type: Select
    on: tier
    cases:
      free: tiers/free.md
      pro:  tiers/pro.md
    default: free
  - name: task
    text: "Answer this question: {{question}}"
```

`support/tiers/free.md`:

```markdown
Offer basic help.
```

`support/tiers/pro.md` — the tag moves into front-matter:

```markdown
---
tags: [escalation]
---
Offer priority help. Always mention escalation.
```

`user_message.md` — a bare Markdown file *is* a unit:

```markdown
{{question}}
```

`triage.assembly.yaml` — the assembly. A part's `name` is its identifier; `role`
is a separate, *optional* label (leave it off for a role-less message — a plain
document):

```yaml
name: triage
parts:
  - name: context
    role: system
    unit: support
    bind:
      tier: "{{tier}}"
      question: "{{question}}"
  - name: ask
    role: user
    unit: user_message
    bind:
      question: "{{question}}"
```

Load it and check the claim that the loader is just a compiler:

```python
from peisinoe_tools.storage import load

pkg = load("support.prompt")
loaded = pkg.unit("support")

built_hash  = support.resolve({"tier": "pro", "question": "x"}).structure_hash
loaded_hash = loaded.resolve({"tier": "pro", "question": "x"}).structure_hash
print(built_hash == loaded_hash)   # True
```

The on-disk package and the hand-built Python object have the **same
structure hash**. Anything keyed to that identity — caches, eval results,
attribution — survives the move to files unchanged.

The full assembly works the same way:

```python
prompt = pkg["triage"]
prompt.resolve({"tier": "pro", "question": "How do I reset my password?"}).materialize()
```

## 5. Target an eval at one branch

The pro policy says "always mention escalation" — let's test that the model
actually does. The eval targets the `escalation` tag, so it runs only against
variants where that block is live:

```python
from peisinoe_tools.evals import EvalSpec, Target, Contains, plan, run, SimulatedModel

spec = EvalSpec("mentions_escalation",
                Target(all_of=("escalation",)),
                Contains("escalation"))

pl = plan(support, [spec])
print(len(pl.tasks))    # 1 — only the "pro" variant carries the tag
```

Run it. `SimulatedModel.echo()` returns the prompt text back, so this stays
deterministic while you develop — swap in a real model later, nothing else
changes (see [evals — connect a real model](evals.md#connect-a-real-model)):

```python
results = run(support, pl, SimulatedModel.echo())
print(results[0].score.verdict)   # Verdict.PASS
```

## 6. Find the branch you missed

Your eval passes. Are you done? Ask what the plan *covered*:

```python
from peisinoe_tools.evals import coverage

cov = coverage(pl)
print(cov.config_covered, "/", cov.config_total)   # 1 / 2
print(cov.branches_uncovered)                      # ('support > policy=free',)
```

The `free` branch — one of the two variants from step 2 — has no eval at all.
A passing suite and an untested branch, in one line. Close the gap with a spec
that targets the variants *without* the tag:

```python
spec_free = EvalSpec("free_is_helpful",
                     Target(none_of=("escalation",)),
                     Contains("help"))

pl = plan(support, [spec, spec_free])
cov = coverage(pl)
print(cov.config_covered, "/", cov.config_total)   # 2 / 2
print(cov.branches_uncovered)                      # ()
```

Full coverage of the branch space — and because the plan is content-addressed,
if the prompt or the targeting changes later, `stale()` can tell you exactly
which results to re-run.

---

## Where next

You have the whole loop: build → identify → author on disk → target → cover.
From here:

- **[Core](core.md)** — `Arrange` (ordered multi-select), `Child` (composition),
  multimodal parts, redaction.
- **[Storage](storage.md)** — the full `unit.yaml` surface, binary holes in
  plain Markdown, package boundaries, versions and imports across packages.
- **[Evals](evals.md)** — datasets, scorers, repeats and aggregation, caching,
  baselines, staleness.
- **[examples/](../examples/)** — runnable versions of these flows, plus real
  model integrations (Anthropic SDK, OpenAI-compatible servers, MLX).
