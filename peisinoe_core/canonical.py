"""Canonical encoding — the byte-exact, cross-language conformance surface.

Everything that gets hashed is first turned into a *canonical value* (the
JSON data-model subset: ``str | int | None | list | dict`` with ``str``
keys) and then serialized to bytes by :func:`canonical_encode`.

The serialization is a length-prefixed, bencode-like scheme chosen for
**unambiguous reproducibility across languages** — no floating point, no
string-escaping variants, no insignificant whitespace, no reliance on a
particular JSON library's key-ordering or Unicode-escaping rules. Any
implementation that produces these exact bytes will produce the exact same
hashes.

Grammar (all output is ASCII framing around UTF-8 string payloads)::

    None      -> "n"
    int       -> "i" <decimal> "e"            e.g. i123e, i-5e
    str       -> "s" <utf8-byte-length> ":" <NFC-normalized UTF-8 bytes>
    list      -> "l" <item>* "e"
    dict      -> "d" (<key:str> <value>)* "e"  keys sorted by encoded bytes

``bool`` and ``float`` are rejected: ``bool`` because ``True``/``1`` must
never alias, ``float`` because it has no canonical decimal form.
"""

from __future__ import annotations

import itertools
import unicodedata
from collections.abc import Mapping, Sequence

# A value that canonical_encode accepts. (Documentation alias — runtime
# checks below enforce it precisely, including rejecting bool/float.)
CanonicalValue = object


def _encode(value: object, out: list[bytes]) -> None:
    # Order matters: bool must be checked before int (bool subclasses int).
    if value is None:
        out.append(b"n")
    elif isinstance(value, bool):
        raise TypeError("bool is not a canonical value (use int 0/1 explicitly)")
    elif isinstance(value, int):
        out.append(b"i")
        out.append(str(value).encode("ascii"))
        out.append(b"e")
    elif isinstance(value, str):
        data = unicodedata.normalize("NFC", value).encode("utf-8")
        out.append(b"s")
        out.append(str(len(data)).encode("ascii"))
        out.append(b":")
        out.append(data)
    elif isinstance(value, float):
        raise TypeError("float has no canonical encoding (pass decimals as str)")
    elif isinstance(value, Mapping):
        items = []
        for key, val in value.items():
            if not isinstance(key, str):
                raise TypeError(f"canonical map keys must be str, got {type(key).__name__}")
            key_buf: list[bytes] = []
            _encode(key, key_buf)
            items.append((b"".join(key_buf), val))
        items.sort(key=lambda kv: kv[0])  # bytewise sort by encoded key
        # Two distinct keys may NFC-normalize to the same encoded bytes; the
        # result would be insertion-order-dependent — the opposite of canonical.
        for prev, cur in itertools.pairwise(items):
            if prev[0] == cur[0]:
                raise TypeError(f"canonical map keys collide after NFC normalization: {cur[0]!r}")
        out.append(b"d")
        for enc_key, val in items:
            out.append(enc_key)
            _encode(val, out)
        out.append(b"e")
    elif isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError("bytes-like values are not canonical (wrap bytes in a Blob)")
    elif isinstance(value, Sequence):
        out.append(b"l")
        for item in value:
            _encode(item, out)
        out.append(b"e")
    else:
        raise TypeError(f"not a canonical value: {type(value).__name__}")


def canonical_encode(value: object) -> bytes:
    """Serialize a canonical value to its deterministic byte form."""
    out: list[bytes] = []
    _encode(value, out)
    return b"".join(out)
