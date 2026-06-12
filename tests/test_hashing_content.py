"""Phase 1 — hashing + content parts."""

from __future__ import annotations

import hashlib

import pytest

from peisinoe_core.content import Blob, Input, Ref, Text, value_canonical
from peisinoe_core.errors import InvalidInputType, UnhashableContent
from peisinoe_core.hashing import HASHSPEC, node_hash


def test_node_hash_deterministic_and_prefixed() -> None:
    a = node_hash("text", b"payload")
    b = node_hash("text", b"payload")
    assert a == b
    expected = hashlib.sha256(
        f"peisinoe/{HASHSPEC}/".encode() + b"text" + b"\x00" + b"payload"
    ).hexdigest()
    assert a == expected


def test_domain_separation() -> None:
    # Same payload under different tags must differ.
    assert node_hash("text", b"x") != node_hash("blob", b"x")


def test_unknown_tag_rejected() -> None:
    with pytest.raises(ValueError):
        node_hash("not_a_tag", b"x")


def test_text_sha_stable_and_raw_matters() -> None:
    assert Text("hello").sha == Text("hello").sha
    assert Text("hello").sha != Text("world").sha
    # raw flag is part of the template identity
    assert Text("a {{x}}").sha != Text("a {{x}}", raw=True).sha


def test_blob_fingerprint_and_sha() -> None:
    data = b"\x89PNG\r\n"
    blob = Blob("image/png", data)
    assert blob.fingerprint == hashlib.sha256(data).hexdigest()
    # memoized: same object returned
    assert blob.fingerprint is blob.fingerprint
    assert blob.sha == Blob("image/png", data).sha
    # media_type is part of identity
    assert blob.sha != Blob("application/octet-stream", data).sha


def test_ref_uri_excluded_from_sha() -> None:
    fp = "a" * 64
    r1 = Ref("image/png", "file:///a.png", fingerprint=fp)
    r2 = Ref("image/png", "s3://bucket/b.png", fingerprint=fp)
    assert r1.sha == r2.sha  # uri is transport metadata, not identity
    # fingerprint IS part of identity
    assert r1.sha != Ref("image/png", "file:///a.png", fingerprint="b" * 64).sha


def test_ref_without_fingerprint_is_unhashable() -> None:
    with pytest.raises(UnhashableContent):
        _ = Ref("image/png", "file:///a.png").sha


def test_input_sha() -> None:
    assert Input("photo").sha == Input("photo").sha
    assert Input("photo").sha != Input("avatar").sha


def test_value_canonical_distinguishes_types() -> None:
    assert value_canonical("5") != value_canonical(5)
    assert value_canonical(Blob("image/png", b"x")) == {"blob": Blob("image/png", b"x").sha}
    with pytest.raises(InvalidInputType):
        value_canonical(True)
    with pytest.raises(InvalidInputType):
        value_canonical(1.5)
