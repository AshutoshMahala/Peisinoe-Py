# Reference: compatibility contract

What holds stable across releases, and how changes are governed.

## Hashing

- `structure_hash`, `instance_hash`, and `full_version()` are SHA-256 over a
  canonical, length-prefixed encoding. The contract is pinned by **golden
  vectors** (`testvectors/core.json`): fixed templates and inputs with their
  expected digests, checked by `tests/test_vectors.py`.
- The vectors carry `HASHSPEC` (currently `1`). Any *intentional* change to the
  encoding or hashing bumps `HASHSPEC`, which opens a **disjoint hash
  namespace** — old and new hashes can never collide or be confused.
- **Additive shapes do not bump `HASHSPEC`.** A new value or node kind gets a
  new, disjoint encoding; every pre-existing hash stays byte-identical, which
  each addition proves by regenerating the vectors and diffing. (Examples:
  `Assembly.params`, binary sequences.)
- Other implementations validate themselves against the vectors; regenerate
  with `python -m tests.gen_vectors` only after an intentional change.

## What is (and is not) hashed

| Hashed (identity) | Not hashed (metadata / transport) |
|---|---|
| section structure, names, order | `tags` |
| text content, `raw` flag | `markers` |
| binary fingerprints + media types | `Ref.uri` |
| branch selections, `Arrange` order | `sensitive` taint |
| binds; param names and defaults; roles | `version:` labels |
| input values (instance hash only) | file/folder names (when `name:` is declared) |

The declared storage `type:` and `sensitive` are metadata and never hashed
directly — though `type: blob`/`ref` changes what a content file *compiles
to* (an `Input` hole), which does enter structure.

Hashes are computed, never written into files. The one written digest in the
format is `Ref.fingerprint`, which identifies *external* bytes that the
repository does not contain.

## Serialized artifacts (schema 1)

- `to_dict()`/`from_dict()` for units, assemblies, and resolved prompts emit
  `schema: 1`. The vocabulary **evolves additively**: new tags may appear;
  existing tags never change meaning.
- A reader meeting an unknown tag fails loudly (`E.Serialize.Kind.009`) with
  guidance — typically "produced by a newer Peisinoe; upgrade the reader or
  regenerate the artifact".
- Artifacts contain real input values (including `sensitive(...)` ones); treat
  them with the confidentiality of the values inside.

## API stability (0.x)

Versioning follows SemVer. During 0.x, public Python APIs may change between
minor releases; hashing and artifact compatibility are governed by the rules
above independently of the package version.
