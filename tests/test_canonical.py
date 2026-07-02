"""Phase 1 — canonical encoding (the cross-language conformance surface)."""

from __future__ import annotations

import pytest

from peisinoe_core.canonical import canonical_encode


def test_primitives() -> None:
    assert canonical_encode(None) == b"n"
    assert canonical_encode(0) == b"i0e"
    assert canonical_encode(123) == b"i123e"
    assert canonical_encode(-5) == b"i-5e"
    assert canonical_encode("hi") == b"s2:hi"
    assert canonical_encode("") == b"s0:"


def test_str_length_is_utf8_bytes_not_codepoints() -> None:
    # "é" is 2 UTF-8 bytes; "🎉" is 4.
    assert canonical_encode("é") == b"s2:" + "é".encode()
    assert canonical_encode("🎉") == b"s4:" + "🎉".encode()


def test_nfc_normalization() -> None:
    composed = "é"  # é
    decomposed = "é"  # e + combining acute
    assert composed != decomposed
    assert canonical_encode(composed) == canonical_encode(decomposed)


def test_list_and_dict() -> None:
    assert canonical_encode([1, "a"]) == b"li1es1:ae"
    assert canonical_encode([]) == b"le"
    assert canonical_encode({}) == b"de"
    assert canonical_encode({"a": 1}) == b"ds1:ai1ee"


def test_dict_keys_sorted_bytewise_deterministically() -> None:
    a = canonical_encode({"b": 1, "a": 2})
    b = canonical_encode({"a": 2, "b": 1})
    assert a == b  # insertion order does not matter
    assert a == b"ds1:ai2es1:bi1ee"


def test_nested() -> None:
    val = {"cases": [["free", "x"], ["pro", "y"]], "on": "tier"}
    # deterministic regardless of construction order
    assert canonical_encode(val) == canonical_encode(
        {"on": "tier", "cases": [["free", "x"], ["pro", "y"]]}
    )


def test_bool_rejected() -> None:
    with pytest.raises(TypeError):
        canonical_encode(True)
    with pytest.raises(TypeError):
        canonical_encode({"x": False})


def test_float_rejected() -> None:
    with pytest.raises(TypeError):
        canonical_encode(1.5)


def test_non_str_keys_rejected() -> None:
    with pytest.raises(TypeError):
        canonical_encode({1: "a"})


def test_bytes_like_rejected() -> None:
    # bytes-like values must be rejected, not silently encoded as int lists
    with pytest.raises(TypeError):
        canonical_encode(b"ab")
    with pytest.raises(TypeError):
        canonical_encode(bytearray(b"ab"))
    with pytest.raises(TypeError):
        canonical_encode(memoryview(b"ab"))


def test_nfc_colliding_keys_rejected() -> None:
    # Two distinct keys that NFC-normalize to the same bytes would make the
    # encoding insertion-order-dependent — the opposite of canonical.
    composed = "\u00e9"  # é as one code point
    decomposed = "e\u0301"  # e + combining acute
    assert composed != decomposed
    with pytest.raises(TypeError):
        canonical_encode({composed: 1, decomposed: 2})


def test_non_bmp_keys_sort_by_utf8_bytes() -> None:
    # U+FFFF (ef bf bf) sorts before U+1F600 (f0 9f 98 80) in UTF-8 byte
    # order; ports sorting by UTF-16 code units would get this backwards.
    enc = canonical_encode({"\U0001f600": 1, "￿": 2})
    assert enc == b"ds3:" + "￿".encode() + b"i2es4:" + "\U0001f600".encode() + b"i1ee"
