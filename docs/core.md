# Core

`peisinoe_core` is **deterministic, content-addressed prompt composition**. You
build prompts from typed, immutable values and resolve them against inputs
(declarative branch selection + scoped variable binding). A resolved prompt
exposes structure and instance hashes — defined by a canonical encoding, with
golden vectors so other implementations can reproduce them; materialization
produces messages without changing those identities.

It **produces prompts; it does not send them.** No model calls, no provider
routing, no streaming, no telemetry — those belong to whatever consumes the
prompts. Because a prompt is a self-contained value, it has a deterministic
*identity*: you can attribute, cache, compare, and enumerate it.

Zero runtime dependencies — the standard library only.

---

## Getting started

A `Unit` is a complete prompt: declared params, and an ordered list of sections.

```python
import peisinoe_core as p

greeting = p.Unit("greeting", params=("name",), sections=(
    p.Static("body", p.Text("Hello {{name}}.")),
))

r = greeting.resolve({"name": "Ada"})
r.structure_hash      # identity of the *variant* (values excluded)
r.instance_hash       # identity of *this filled prompt* (values included)
r.materialize()       # (Message(role=None, parts=(Text("Hello Ada."),)),)
r.materialize_text()  # "Hello Ada." — convenience for the text-only case
```

`materialize()` is canonical: typed, role-tagged `Message`s of typed `Part`s.
`materialize_text()` is a convenience that only works when every part is text.

That's the whole loop: **build → resolve → materialize**, with a content hash at
every step. For a guided end-to-end walk (branching, identities, on-disk
authoring, eval coverage), start with the [tutorial](tutorial.md).

---

## Concepts

### Typed content parts

A section's content is a sequence of **typed parts** — text is one kind among
several, not the assumed default. (A bare string passed to `Static` is
shorthand: it becomes a `Text` part.)

- **`Text`** — UTF-8 text; the only part that takes `{{placeholders}}`.
- **`Blob`** — inline bytes (an image, audio, any binary) with a media type.
- **`Ref`** — external bytes *by reference* (a path, `s3://…`), identified by a
  content `fingerprint` so it can be hashed without loading.
- **`Input`** — a typed hole filled by an input value at resolve time; how a
  `Blob`/`Ref` *input* enters a prompt (placeholders only work inside text).

### Units and Assemblies — where roles live

- A **`Unit`** is a self-contained prompt (params + sections). Its materialized
  messages have **no role** (`role=None`).
- An **`Assembly`** arranges units into messages via `MessageSpec`. A message's
  **role is an optional free label** (`system`/`user`/`assistant` are the chat
  conventions; `None` = a role-less message — a plain document). Roles live
  *only* here — a unit doesn't know about them — and the core never interprets
  a role; it preserves and hashes it.

### Branching, ordering, composition

Three section kinds shape the prompt beyond static text:

- **`Select`** — declarative branching on a param. The *one* mechanism for
  feature flags, A/B variants, and value-based selection. Each case is itself a
  section (so they nest).
- **`Arrange`** — *ordered multi-select*: a list-valued param picks which items
  appear **and in what order** (two orders of the same items are different
  prompts → different hashes).
- **`Child`** — composition: embed another unit, **binding** its params to the
  parent's (`{"who": "{{person}}"}`).

### The two identities (and a third)

The core exposes three related identities — per-node hashes compose upward
(a Merkle tree):

- **`structure_hash`** — the resolved *structure*: which sections, which branch,
  which order — **values excluded**. The attribution / eval-targeting key. Same
  variant with different input values → **same** `structure_hash`.
- **`instance_hash`** — structure **plus** values. The cache key. Different values
  → different `instance_hash`.
- **`full_version()`** — the *whole template*, all branches at once (an opt-in
  id for "did the template change at all").

All three are derived from a canonical, length-prefixed encoding + SHA-256 —
reproducible across processes, and accompanied by golden vectors
(`testvectors/core.json`) so other implementations can reproduce them.

### The reachable variant space is enumerable

Because branching is declarative, the set of distinct variants a template can
produce is finite and **enumerable** (`enumerate_reachable()`), deduped by
`structure_hash`. This is what makes coverage and eval-targeting possible (see
[evals](evals.md)).

### Redaction — mark at the source

Wrap a sensitive input with `sensitive(...)`. The taint rides with the value
through binding and into the materialized text. Materialized parts then expose
**two readers**: `get_raw()` (the real value — a deliberate, auditable exposure)
and `get_safe(redactor)` (masked, for logs/displays). Sensitivity is metadata —
it is **never hashed**, so it never changes a prompt's identity.

A mark can cover part of a text value. `sensitive(text, spans=[(start, end), …])`
marks only those characters, so a key inside a user's message is masked and the
message is not. *Finding* what to mark is the caller's: pass what your detector
returned.

Three boundaries to know: a serialized `ResolvedPrompt` (`to_dict()`) contains
the real values (a backend must be able to materialize it) — treat the
artifact with the same confidentiality as the values in it. `instance_hash`
covers the real values, so a guess at a short one (a PIN, an email) can be
checked against it — keep it as private as that. And branching on
a sensitive param discloses which case its value matched (in `selections`,
`meta`, and observer events) — don't `Select` on secrets you can't reveal at
case-key granularity.

### Stand-ins — values the model never sees

Redaction is for what people see: the model still gets the real value. A
`StandIns` table is for when it should not. `hide` puts a token such as
`[secret-9f3c21aa-1]` in place of each marked value, the model uses the token
as it would the value, and `restore` puts the value back in a tool call's
arguments just before the call runs. A value keeps its token from turn to turn,
unless something else that is hidden overlaps it. `hide` also covers every exact
copy of a value it has learned, marked or not, so a secret that comes back in a
tool's result stays hidden. It is a step over materialized messages and changes no
hash.

A sensitive param bound to `"{{a}}: {{b}}"` marks the literal text too. That text
has a token of its own, but it is not learned, so it is not looked for elsewhere.

Know its limits:

- **Restoring is a way out for a secret.** A page the model reads can tell it to
  put a token in a request to someone else. `restore` only puts back what you
  `allow`: check `uses` for each call, or ask.
- **Only text.** A sensitive image or file has no stand-in, so `hide` raises
  `NoStandIn`. A file's URI is not searched.
- **Only exact copies.** An encoded or escaped copy is not found, and a value
  shorter than `min_length` is hidden only where it is marked.
- **A token in a text stands for its value**, wherever the text came from. Make
  the prefix random, so that nothing written beforehand can name one.

### Materialization — when bytes are touched

`materialize()` is the only stage that may load bytes. Its `policy` controls
`Ref`s: `eager` loads them now; `lazy`/`hybrid` return a `Deferred` you load on
demand. Materialization **never changes a hash** — identity is fixed at resolve
time.

---

## How-to

### Variables and defaults

```python
unit = p.Unit("u", params=(p.Param("tier", default="free"), "name"), sections=(
    p.Static("hi", "Hi {{name}}."),
))
unit.required_inputs()   # ['name']  — params without a default
```

`{{name}}` substitutes inside `Text`. A `Param` may carry a default; params
without one are required.

### Branch with `Select`

```python
p.Select("plan", on="tier", cases={
    "free": p.Static("f", "Basic."),
    "pro":  p.Static("pp", "Priority."),
}, default="free")
```

### Order/select with `Arrange`

```python
unit = p.Unit("u", params=("layout",), sections=(
    p.Arrange("body", on="layout", items={"a": p.Static("a", "[A]"), "b": p.Static("b", "[B]")}),
))
unit.resolve({"layout": ["b", "a"]}).materialize_text()   # "[B]\n\n[A]" — order is significant
```

### Compose with `Child`

```python
child  = p.Unit("c", params=("who",), sections=(p.Static("s", "Hello {{who}}."),))
parent = p.Unit("par", params=("person",), sections=(
    p.Child("c", child, bind={"who": "{{person}}"}),
))
parent.resolve({"person": "Bo"}).materialize_text()   # "Hello Bo."
```

### Multiple messages with roles (`Assembly`)

```python
system_unit = p.Unit("sys", params=("tier",), sections=(p.Static("s", "Tier: {{tier}}."),))
user_unit   = p.Unit("usr", params=("q",),    sections=(p.Static("q", "{{q}}"),))

asm = p.Assembly("chat", (
    p.MessageSpec("system", system_unit, {"tier": "{{tier}}"}),
    p.MessageSpec("user",   user_unit,   {"q": "{{q}}"}),
))
asm.resolve({"tier": "pro", "q": "hi"}).materialize()   # role-tagged Messages
```

### Multimodal input (a `Blob`/`Ref`)

```python
unit = p.Unit("img", params=("photo",), sections=(p.Static("s", p.Input("photo")),))
r = unit.resolve({"photo": p.Blob("image/png", png_bytes)})
r.materialize()[0].parts    # (Blob('image/png', …),)
```

An `Input` hole also accepts an **ordered list** of `Blob`/`Ref` (variadic —
"up to N reference images" is one param). One hole → N parts, list order
preserved and hashed. The hole is the hole: 1 vs N values is the **same**
`structure_hash` (count/order/content are instance data). Input value shapes,
in full: `str`/`int` (text substitution), `Blob`/`Ref` (one binary),
`[Blob | Ref, …]` (an ordered binary sequence, ≥ 1), `[str, …]` (`Arrange`
key selection — `[]` included), and `sensitive(...)` around any of them
(`spans` only around text).

```python
r1 = unit.resolve({"photo": [img_a]})
r3 = unit.resolve({"photo": [img_a, img_b, img_c]})
r1.structure_hash == r3.structure_hash   # True — one variant, any count
```

### Mark and redact sensitive values

```python
unit = p.Unit("s", params=("email",), sections=(p.Static("b", "Contact {{email}}."),))
part = unit.resolve({"email": p.sensitive("a@b.com")}).materialize()[0].parts[0]
part.get_raw()    # "Contact a@b.com."
part.get_safe()   # "Contact [REDACTED]."   (only the tainted span is masked)
```

Mark part of a value with `spans`, in characters, end excluded:

```python
note = "my address is a@b.com, thanks"
found = [m.span() for m in EMAIL.finditer(note)]          # your detector: [(14, 21)]
part = unit.resolve({"email": p.sensitive(note, spans=found)}).materialize()[0].parts[0]
part.get_safe()   # "Contact my address is [REDACTED], thanks."
```

### Keep a value from the model

```python
import secrets

table = p.StandIns("secret-" + secrets.token_hex(4))     # one for a whole conversation
table.learn(api_key)                                     # known by other means (optional)

hidden = table.hide(resolved.materialize())              # send these messages
call = ask(hidden)                                       # a tool call, with tokens in it

wanted = table.uses(call.arguments)                      # what it would put back: decide, or ask
result = run(table.restore(call.arguments, allow=wanted))

# the tool's result is the next turn's input; mask what it repeats
unit.resolve({"result": p.sensitive(result, spans=table.find(result))})
```

Tell the model what the tokens are, pass *parsed* arguments (a value with a quote
would change JSON text), and keep what the model wrote in the conversation, not
what `restore` returned.

### Enumerate the variant space

```python
for config in unit.enumerate_reachable():
    config.selections        # human-readable branch picture
    config.structure_hash    # the variant's identity
```

### Get identities for attribution / caching

```python
r = unit.resolve(inputs)
r.structure_hash   # attribute results to a variant (stable across input values)
r.instance_hash    # cache key for this exact filled prompt
unit.full_version()  # did the whole template change?
```

---

## Reference

- **[Diagnostics](reference/diagnostics.md)** — the WDP code format, severities,
  sequence vocabulary, and every error/warning code by class.
- **[Compatibility contract](reference/compatibility.md)** — what is hashed,
  golden vectors, `HASHSPEC`, artifact schema policy.
- The public Python surface is `peisinoe_core.__all__`; each symbol carries a
  docstring. For the eval layer built on these identities, see
  [evals](evals.md).
