# Peisinoe (Python core)

Deterministic, content-addressed **prompt composition** — the Python
reference implementation of the Peisinoe core.

Peisinoe builds prompts from typed, immutable values, resolves them against
inputs (declarative branch selection + scoped variable binding), and gives
every resolved structure and materialized instance a content-derived hash
that is stable across processes and languages. It does **not** call models,
route to providers, stream, or collect telemetry — it produces prompts;
consumers send them somewhere.

## Why

- **Typed content from day one.** A message's content is a sequence of
  typed parts (`Text`, `Blob`, `Ref`, `Input`) — never a bare string that
  later needs a painful migration to support images/audio.
- **Two identities, computed from per-node hashes.** `structure_hash` (the
  resolved path, values excluded) is the A/B-attribution and
  eval-invalidation key; `instance_hash` (path + values) is the cache key.
  `full_version()` is the opt-in whole-design id.
- **Declarative branching.** `Select` is the one mechanism for feature
  flags, A/B variants, and value-based selection — and the full space of
  branches is enumerable.
- **Bring-your-own observability.** Structured events through a zero-dep
  `Observer` protocol; events carry names, paths, hashes, sizes — never
  content bytes or input values.
- **Zero runtime dependencies.** Standard library only.

## Install (development)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest          # 77 tests
ruff check . && mypy peisinoe_core
```

## Quick start

```python
import peisinoe_core as p

# A single unit is a complete prompt.
unit = p.Unit(
    "greeting",
    params=("name",),
    sections=(p.Static("body", p.Text("Hello {{name}}.")),),
)
r = unit.resolve({"name": "Ada"})
r.structure_hash          # stable across all names
r.instance_hash           # unique to (template, name="Ada")

# materialize() is canonical: typed, role-tagged Messages of typed Parts.
r.materialize()           # (Message(role=None, parts=(Text("Hello Ada."),)),)
r.materialize_text()      # "Hello Ada." — convenience for the text-only case
```

### Branching, binding, multi-modal, roles

```python
import peisinoe_core as p

rules = p.Select(
    "rules",
    on="tier",
    cases={
        "free": p.Static("free", "Be brief."),
        "pro": p.Static("pro", p.Text("Extended rules, limit {{limit}}.")),
    },
    default="free",
)
system = p.Unit(
    "SystemPrompt",
    params=("tier", "username", "diagram", p.Param("limit", default="10")),
    sections=(
        p.Static("heading", p.Text("You assist {{username}}.")),
        rules,
        p.Static("diagram", p.Input("diagram")),   # a typed hole for binary
    ),
)
chat = p.Assembly(
    "support",
    messages=(
        p.MessageSpec(
            "system",
            system,
            bind={"tier": "{{tier}}", "username": "{{username}}", "diagram": "{{diagram}}"},
        ),
    ),
)

img = p.Ref("image/png", "s3://bucket/arch.png", fingerprint="9f2c...")
r = chat.resolve({"tier": "pro", "username": "Ada", "diagram": img})
r.selections              # {"[0:system] SystemPrompt > rules": "pro"}

messages = r.materialize(policy="lazy")   # the image stays a Deferred until .load()
chat.full_version()       # whole-design id (all branches; needs fingerprints)
```

### Serialize a compiled artifact

```python
import json
data = json.dumps(r.to_dict())                       # the "object code"
restored = p.ResolvedPrompt.from_dict(json.loads(data))
assert restored.instance_hash == r.instance_hash      # bytes-stable identity
```

## Layout

```
peisinoe_core/
├── canonical.py   # deterministic byte encoding (conformance surface)
├── hashing.py     # SHA256 node_hash + HASHSPEC
├── content.py     # Text, Blob, Ref, Input
├── sections.py    # Param, Static, Select, Child
├── unit.py        # Unit, Assembly, MessageSpec + build validation
├── resolve.py     # resolution → ResolvedPrompt (+ structure/instance hash)
├── materialize.py # Message, Deferred, eager/lazy/hybrid rendering
├── sources.py     # ContentSource protocol, FileSource
├── serialize.py   # to_dict / from_dict (schema 1)
├── observe.py     # Observer protocol + events
├── errors.py      # exception hierarchy (WDP codes)
└── wdp.py         # diagnostic-code formatting

testvectors/core.json   # golden hashes — the cross-language conformance lock
```

Regenerate vectors after an *intentional* hashing change (then bump
`HASHSPEC`): `python -m tests.gen_vectors`.
