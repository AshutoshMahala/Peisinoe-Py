"""Regenerate testvectors/core.json from the fixtures in test_vectors.

Run from the repo root:  python -m tests.gen_vectors

Only run this when you have *intentionally* changed the canonical encoding
or hashing — and then bump HASHSPEC. The golden file is the conformance
reference other implementations (e.g. a Rust port) must reproduce.
"""

from __future__ import annotations

import json

from tests.test_vectors import VECTORS_PATH, compute_vectors


def main() -> None:
    VECTORS_PATH.parent.mkdir(parents=True, exist_ok=True)
    VECTORS_PATH.write_text(json.dumps(compute_vectors(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {VECTORS_PATH}")


if __name__ == "__main__":
    main()
