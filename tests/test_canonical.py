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
