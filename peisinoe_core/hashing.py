"""Content-addressed hashing.

SHA256 over the canonical encoding (see :mod:`peisinoe_core.canonical`).
SHA256 is chosen because it is collision-resistant (an identity collision
would silently merge two different prompts), in the standard library
(zero-dependency), and byte-identical across every language's stdlib (so a
future Rust port reproduces these hashes exactly). The workload is not
hash-bound, so a "faster" non-cryptographic hash would buy nothing while
risking collisions.

Every hash is domain-separated: ``SHA256("peisinoe/<HASHSPEC>/" + tag +
"\\x00" + payload)``. The ``HASHSPEC`` prefix is the algorithm escape
hatch — bumping it opens a disjoint hash namespace that can never collide
with the old one.
"""

from __future__ import annotations

import hashlib

from .canonical import canonical_encode

#: Hash specification version. Bump to migrate the algorithm or encoding;
#: old and new hashes then live in disjoint namespaces.
HASHSPEC = 1

_PREFIX = f"peisinoe/{HASHSPEC}/".encode("ascii")

# Domain tags. One per node kind; keeps a Text("x") hash distinct from a
# Ref whose payload happens to encode to the same bytes.
_TAGS = frozenset(
    {
        "text",
        "blob",
        "ref",
        "input",
        "static",
        "select",
        "arrange",
        "child",
        "unit",
        "assembly",
        "message",
        "structure",
        "instance",
        "redact",
    }
)


def node_hash(tag: str, payload: bytes) -> str:
    """Domain-separated SHA256 of ``payload`` under ``tag`` → hex digest."""
    if tag not in _TAGS:
        raise ValueError(f"unknown hash domain tag: {tag!r}")
    h = hashlib.sha256()
    h.update(_PREFIX)
    h.update(tag.encode("ascii"))
    h.update(b"\x00")
    h.update(payload)
    return h.hexdigest()


def hash_value(tag: str, value: object) -> str:
    """Canonical-encode ``value`` then :func:`node_hash` it under ``tag``."""
    return node_hash(tag, canonical_encode(value))
