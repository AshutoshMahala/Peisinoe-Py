"""Core composition — Unit / Select, the two hashes, and materialize().

No evals here, just the core: how a prompt is built, identified, and rendered.

    python examples/core/compose.py
"""

from __future__ import annotations

import peisinoe_core as p


def main() -> None:
    support = p.Unit("support", params=("tier", "name"), sections=(
        p.Static("greeting", "Hi {{name}}.", tags=("greeting",)),
        p.Select("policy", on="tier", cases={
            "free": p.Static("f", "Basic help."),
            "pro":  p.Static("pp", "Priority help."),
        }, default="free"),
    ))

    # structure_hash = the variant (which branch); VALUES EXCLUDED.
    # instance_hash  = variant + values (the cache key).
    ada = support.resolve({"tier": "pro", "name": "Ada"})
    bob = support.resolve({"tier": "pro", "name": "Bob"})
    print("same branch, different names:")
    print("  structure_hash equal? ", ada.structure_hash == bob.structure_hash)  # True
    print("  instance_hash  equal? ", ada.instance_hash == bob.instance_hash)     # False

    # materialize() is canonical: typed, role-tagged Messages of typed Parts.
    print("materialize():     ", ada.materialize())
    print("materialize_text():", repr(ada.materialize_text()))

    # the reachable variant space is enumerable
    print("variants:")
    for config in support.enumerate_reachable():
        print(f"  {config.selections} -> {config.structure_hash[:8]}…")


if __name__ == "__main__":
    main()
