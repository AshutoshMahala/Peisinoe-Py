# Evals

`peisinoe_tools.evals` is a **structure-aware** eval layer. Where most eval tools
treat a prompt as a flat template and ask "did these test cases pass?", Peisinoe
treats a prompt as a *branching program* and also answers **"which parts of my
prompt has my eval suite actually exercised?"** — with content-addressed
identities so results stay comparable and selectively invalidatable.

It **records and scores; it does not control.** It plans, targets, passes the
prompt to a bring-your-own model, and scores what comes back. A model or scorer
that misbehaves becomes evidence (an `ERROR` verdict), never a crash, and never an
attempt to steer the model.

The package itself does no network I/O and carries no third-party dependency; you
develop and test **deterministically** against a `SimulatedModel`, then drop in a
real `Model` — which may, of course, be networked and nondeterministic (see
[How-to → Connect a real model](#connect-a-real-model)).

---

## Getting started

A prompt that branches on `tier`, with two blocks tagged for targeting:

```python
import peisinoe_core as p
from peisinoe_tools.evals import EvalSpec, Target, Contains, plan, run, SimulatedModel

support = p.Unit("support", params=("tier",), sections=(
    p.Static("greeting", "Hello!", tags=("greeting",)),
    p.Select("policy", on="tier", cases={
        "free": p.Static("f", "Basic help."),
        "pro":  p.Static("pp", "Priority help. Be thorough.", tags=("safety",)),
    }, default="free"),
))
```

Describe *what* to test and *which* variants it targets, then plan and run:

```python
spec = EvalSpec("mentions_help", Target(all_of=("safety",)), Contains("help"))

pl = plan(support, [spec])
# pl.tasks → one task: the "pro" variant (the only one tagged "safety")

results = run(support, pl, SimulatedModel.echo())
results[0].score.verdict          # Verdict.PASS
```

`SimulatedModel.echo()` returns the prompt text back, so `Contains("help")`
passes. Swap in a real model later — the rest is identical.

Now ask what your suite *missed*:

```python
from peisinoe_tools.evals import coverage

cov = coverage(pl)
cov.config_covered, cov.config_total   # 1, 2
cov.branches_uncovered                 # ("support > policy=free",)
```

You targeted the `pro` branch; the `free` branch is untested. That question —
*which branches did my evals reach?* — is the layer's reason to exist.

---

## Concepts

### Targeting by tags

Blocks carry opaque **tags** (`tags=("safety",)`). Tags are never hashed; the core
just collects, per reachable variant, which tags are live. A `Target` is a
declarative predicate over them:

- `all_of` / `any_of` / `none_of` — tag constraints;
- `structure_hash="…"` — pin one exact variant (cannot be combined with tags).

`plan()` matches each spec's target against the reachable variants and emits one
**task** per (matched variant, spec). Targeting a tag no block uses, or one that
matches zero reachable variants, yields a coded warning (with a did-you-mean) —
not a silent empty run.

### The identities

`structure_hash` (from the core) names a *prompt variant* — it does **not**
name the eval. The eval layer adds three more, content-addressed like the
core, each answering a different question:

- **`eval_spec_hash`** — *what was tested and how*: target + scorer identity +
  metric + dataset version.
- **`plan_fingerprint`** — the *whole targeting plan*. It includes a **reachable
  tag index**, so *moving* a tag between branches changes the fingerprint even
  though `structure_hash` / `full_version` / the tag *set* are unchanged. (Tags
  aren't hashed by the core; this is how targeting changes are still detected.)
- **`run_fingerprint(meta)`** — a helper that hashes a run's *comparability
  class* (model, params, harness, scorer, dataset) from an `EvalRunMeta`. Results
  don't carry it automatically yet — use it yourself as the `cache_namespace` /
  `baseline_id`, and as the evidence trail for *when two result sets are
  comparable*.

Because everything is content-addressed, `stale(prior, current)` can tell you
exactly which variants changed, appeared, disappeared, or got re-targeted.

### Coverage

Coverage is always **"reachable variants under the declared domains,"** never "all
possible behaviour." Two honest measures:

- **config coverage** — reachable variants that some eval targets;
- **branch coverage** — Select *cases* / Arrange *items* exercised by targeted
  variants. Arrange is **item-level, not ordering-level** (orderings are
  factorial — never the denominator).

The system knows what is *reachable*, not what is *valid*: pass `exclude` (see
[How-to](#check-coverage-and-exclude-invalid-combinations)) to drop combinations you declare
impossible from the denominator.

### Datasets and the cross

A `Row` provides input values (and an optional `expected`, and `prelude` — see
below). When you run a dataset against a plan, rows compose with the variant space
via **"partial crosses, full pins,"** which you control with the `cross` option:

- **`Cross.ALL`** (default) — a *partial* row (content only) fans out across all
  targeted variants; a *full* row (one that sets a branch param) pins its own
  variant.
- **`Cross.PINNED`** — each row resolves to the single variant its inputs select;
  one run per row, no fan-out.

Rows that match no targeted variant are reported in `unmatched` with a reason
(`unresolved` = bad inputs/wrong template; `no-targeted-variant` = a legitimate
miss) — so a broken dataset is never a silent skip.

### Multi-turn priming

The layer never drives a turn loop (that would be control). Three shapes cover
multi-turn:

- *static multi-message prompt* → an `Assembly` (one request);
- *static priming / conversation history* (LoCoMo-style) → `Row.prelude` (prior
  turns, prepended before the final prompt in one `generate` call);
- *interactive/adaptive driving* → a bring-your-own `Model` that owns the loop and
  returns the final output + `transcript`.

### Scoring

A `Scorer` carries both an `identity` (hashed by `eval_spec_hash`) and a `score()`
method, so what runs and what was hashed never drift. A `Score` has a `Verdict`
(`PASS` / `FAIL` / `PARTIAL` / `ERROR` / `SKIP`), an optional numeric `value`, and
`detail`. **Missing evidence is `SKIP`, not `FAIL`** (e.g. a latency assertion when
the harness reported no latency).

---

## How-to

### Target specific variants

```python
from peisinoe_tools.evals import Target

Target(all_of=("safety",))                 # variants where "safety" is live
Target(any_of=("a", "b"), none_of=("x",))  # a OR b, and not x
Target(structure_hash="…")                 # one exact variant (no tags alongside)
```

### Check coverage (and exclude invalid combinations)

```python
from peisinoe_tools.evals import coverage, Exclude

cov = coverage(pl)
cov.config_ratio, cov.branch_ratio
cov.configs_uncovered, cov.branches_uncovered

# declare combinations that are reachable but not valid → drop from the denominator
invalid = Exclude.combos([{"plan > tier": "free", "plan > geo": "eu"}])  # "free + EU" can't happen
pl = plan(template, specs, exclude=invalid)        # also shapes tasks + fingerprint
cov = coverage(pl)
```

`Exclude.combos([...])` is content-addressed (no manual versioning). For arbitrary
logic, use `Exclude(key, predicate)` and bump `key` when the rule changes.

### Run a dataset

```python
from peisinoe_tools.evals import from_records, run_dataset, Cross

rows = from_records([
    {"tier": "pro", "question": "reset password"},      # 'expected' optional
    {"question": "billing"},                            # partial → crosses variants
])
dr = run_dataset(template, pl, rows, model)             # Cross.ALL by default
dr = run_dataset(template, pl, rows, model, cross=Cross.PINNED, repeats=3)
dr.results, dr.unmatched
```

### Write a scorer

Built-ins: `Contains`, `Regex`, `Equals` (uses `ctx.expected`; an output
with a part that is not text never equals it), `ToolCalled`,
`Validate` (bring-your-own predicate); combinators `Not`, `AllOf`, `AnyOf`;
evidence `MaxLatency`/`MaxCost`/`MaxTokens`, `StepCount`/`ToolSequence`/`NoErrors`.

```python
from peisinoe_tools.evals import Contains, Not, ToolCalled, AllOf, ToolSequence

AllOf(Contains("sources:"), Not(ToolCalled("delete")))   # cites sources AND never deletes
ToolSequence("search", "summarize")                      # called in this order
```

A custom scorer is any object with `identity` (a canonical value) and `score`:

```python
from dataclasses import dataclass
from peisinoe_tools.evals import Score, ScoreContext, Verdict

@dataclass(frozen=True)
class MentionsName:
    metric: str = "mentions_name"
    @property
    def identity(self): return "mentions_name:v1"   # hashed into eval_spec_hash
    def score(self, ctx: ScoreContext) -> Score:
        name = ctx.inputs.get("name", "")
        ok = isinstance(name, str) and name in ctx.output.text
        return Score(self.metric, Verdict.PASS if ok else Verdict.FAIL)
```

`ScoreContext` exposes `output` (typed `ModelOutput`), `inputs`, `expected`, and
`config`. An `identity` must be a **canonical value** — a `"name:version"` string
for opaque code (bump it when behaviour changes), or data with no floats/bools
(encode those as strings/ints: `{"max_cost": "0.01"}`).

### Repeat, aggregate, store

```python
from peisinoe_tools.evals import aggregate, InMemoryResultStore

dr = run_dataset(template, pl, rows, model, repeats=5)            # nondeterministic models
for a in aggregate(dr.results):                                   # group by metric (default)
    a.key, a.n, a.pass_rate, a.counts
aggregate(dr.results, by=lambda r: (r.metric, r.structure_hash))  # per variant

store = InMemoryResultStore()
store.extend(dr.results)
# result identity is (structure_hash, eval_spec_hash, row_id, repeat_index)
store.get(metric="mentions_help", repeat_index=0)                # filter results by any field(s)
```

### Compare against a baseline (pairwise)

```python
from peisinoe_tools.evals import pairwise

candidate = run(template, pl, model_b)
baseline  = run(template, pl, model_a)
compared  = pairwise(candidate, baseline, MyJudge(), baseline_id="model-a")
```

`baseline_id` is required — it distinguishes "candidate vs A" from "candidate vs
B" in the result identity.

### Cache responses

```python
from peisinoe_tools.evals import InMemoryCache

run(template, pl, model, repeats=5, cache=InMemoryCache(), cache_namespace="gpt-4o@t0.2")
```

`cache_namespace` is **required** when caching — it identifies the model/params
(a model id, or `run_fingerprint(meta)`), because the prompt hash alone would
reuse output across different models.

### Detect what's stale

```python
from peisinoe_tools.evals import stale

report = stale(prior_plan, current_plan)
report.plan_changed, report.added, report.removed, report.retargeted
```

### Connect a real model

The layer ships **no adapters** (to stay off the provider version-churn
treadmill). Implement the one-method `Model` protocol — `generate(messages) ->
ModelOutput` — wrapping your own call; *your* generation settings
(`temperature`, `thinking`, …) live in your adapter. Copy-paste recipes for
OpenAI-compatible HTTP (Ollama/vLLM/LM Studio), in-process MLX, and the Anthropic
SDK are runnable in [`examples/integrations/`](../examples/integrations/) (and the
zero-setup library examples are in [`examples/evals/`](../examples/evals/)).

---

## Reference

- **[Diagnostics](reference/diagnostics.md)** (including the plan's `W`
  warnings) and the
  **[compatibility contract](reference/compatibility.md)** apply to the eval
  layer's identities as well.
- The public Python surface is `peisinoe_tools.evals.__all__`; each symbol
  carries a docstring.
