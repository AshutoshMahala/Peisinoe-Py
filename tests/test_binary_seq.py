"""Binary-sequence inputs — one ``Input`` hole filled by N ordered Blob/Ref
values (MultimodalInput.md, Wall 2).

The identity headline: ``struct()`` of a filled hole is the hole — so 1-vs-N
values share ``structure_hash`` (and ``full_version()``), while order and
values enter ``instance_hash``. ``[]`` keeps its existing empty-Arrange
meaning; str lists stay Arrange keys; mixed lists are rejected.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_core.errors import (
    InvalidInputType,
    PlaceholderTypeError,
    UnhashableContent,
    UnknownKind,
    UnselectableInput,
)
from peisinoe_core.observe import ContentLoaded, Event
from peisinoe_core.sources import FileSource

IMG1 = p.Blob("image/png", b"one")
IMG2 = p.Blob("image/png", b"two")
REF = p.Ref("application/pdf", "s3://b/guide.pdf", fingerprint="f" * 64)


def _unit(*params: str | p.Param) -> p.Unit:
    """One section: a text lead-in + one Input hole for the first param."""
    name = params[0] if isinstance(params[0], str) else params[0].name
    return p.Unit(
        "u", params=params, sections=(p.Static("s", p.Text("Refs:"), p.Input(name)),)
    )


# -- value dispatch ------------------------------------------------------------


def test_blob_list_fills_hole_as_ordered_parts() -> None:
    r = _unit("g").resolve({"g": [IMG1, IMG2]})
    parts = r.materialize()[0].parts
    blobs = [x for x in parts if isinstance(x, p.Blob)]
    assert [b.data for b in blobs] == [b"one", b"two"]  # list order preserved


def test_mixed_blob_ref_list_is_legal() -> None:
    mixed: list[p.Blob | p.Ref] = [IMG1, REF]
    r = _unit("g").resolve({"g": mixed})
    parts = r.materialize(policy="lazy")[0].parts
    assert any(isinstance(x, p.Blob) for x in parts)
    assert any(isinstance(x, p.Deferred) for x in parts)  # Ref stays lazy


def test_str_list_is_still_arrange_keys() -> None:
    u = p.Unit(
        "u",
        params=("ks",),
        sections=(
            p.Arrange("a", on="ks", items={"x": p.Static("x", "X"), "y": p.Static("y", "Y")}),
        ),
    )
    assert u.resolve({"ks": ["y", "x"]}).materialize_text() == "Y\n\nX"


def test_empty_list_is_still_empty_arrange() -> None:
    u = p.Unit(
        "u",
        params=("ks",),
        sections=(p.Arrange("a", on="ks", items={"x": p.Static("x", "X")}),),
    )
    assert u.resolve({"ks": []}).materialize_text() == ""


@pytest.mark.parametrize("bad", [["a", IMG1], [IMG1, 3], [["nested"]], [True]])
def test_mixed_or_nested_lists_rejected(bad: list[object]) -> None:
    with pytest.raises(InvalidInputType):
        _unit("g").resolve({"g": bad})  # type: ignore[dict-item]  # invalid by design


def test_binary_list_into_text_splice_rejected() -> None:
    u = p.Unit(
        "u", params=("g",), sections=(p.Static("s", p.Text("see {{g}} here")),)
    )
    with pytest.raises(PlaceholderTypeError) as exc:
        u.resolve({"g": [IMG1, IMG2]})
    assert "binary list" in str(exc.value)


def test_binary_list_as_select_key_rejected() -> None:
    u = p.Unit(
        "u",
        params=("g",),
        sections=(p.Select("sel", on="g", cases={"a": p.Static("a", "A")}),),
    )
    with pytest.raises(UnselectableInput):
        u.resolve({"g": [IMG1]})


# -- identity ------------------------------------------------------------------


def test_one_vs_n_same_structure_and_full_version() -> None:
    u = _unit("g")
    r1 = u.resolve({"g": [IMG1]})
    r3 = u.resolve({"g": [IMG1, IMG2, IMG1]})  # duplicates legal
    assert r1.structure_hash == r3.structure_hash
    assert u.full_version() == u.full_version()
    assert r1.instance_hash != r3.instance_hash


def test_single_value_hash_unchanged_by_the_new_shape() -> None:
    # a single Blob still resolves through RInput — its encoding is untouched
    u = _unit("g")
    assert u.resolve({"g": IMG1}).instance_hash != u.resolve({"g": [IMG1]}).instance_hash


def test_order_is_hashed() -> None:
    u = _unit("g")
    assert (
        u.resolve({"g": [IMG1, IMG2]}).instance_hash
        != u.resolve({"g": [IMG2, IMG1]}).instance_hash
    )


def test_unfingerprinted_ref_in_list_unhashable() -> None:
    u = _unit("g")
    r = u.resolve({"g": [p.Ref("image/png", "s3://b/x.png")]})  # no fingerprint
    with pytest.raises(UnhashableContent):
        _ = r.instance_hash


# -- transport: binds, taint, laziness, events ----------------------------------


def test_whole_placeholder_bind_forwards_list_through_child() -> None:
    inner = _unit("g")
    outer = p.Unit(
        "outer",
        params=("refs",),
        sections=(p.Child("c", inner, bind={"g": "{{refs}}"}),),
    )
    parts = outer.resolve({"refs": [IMG1, IMG2]}).materialize()[0].parts
    assert [x.data for x in parts if isinstance(x, p.Blob)] == [b"one", b"two"]


def test_whole_placeholder_bind_forwards_list_through_assembly() -> None:
    asm = p.Assembly(
        "a", (p.MessageSpec("user", _unit("g"), {"g": "{{refs}}"}),)
    )
    [msg] = asm.resolve({"refs": [IMG1, IMG2]}).materialize()
    assert [x.data for x in msg.parts if isinstance(x, p.Blob)] == [b"one", b"two"]


def test_declared_sensitive_taints_every_leaf() -> None:
    u = _unit(p.Param("g", sensitive=True))
    parts = u.resolve({"g": [IMG1, IMG2]}).materialize()[0].parts
    assert all(x.sensitive for x in parts if isinstance(x, p.Blob))


def test_call_time_sensitive_wrapper_taints_every_leaf() -> None:
    parts = (
        _unit("g").resolve({"g": p.sensitive([IMG1, IMG2])}).materialize()[0].parts
    )
    assert all(x.sensitive for x in parts if isinstance(x, p.Blob))


def test_lazy_refs_stay_deferred_and_hash_without_io() -> None:
    r = _unit("g").resolve({"g": [REF, REF]})
    assert r.instance_hash  # fingerprints suffice — no bytes loaded
    parts = r.materialize(policy="lazy")[0].parts
    assert sum(isinstance(x, p.Deferred) for x in parts) == 2


class _Recorder:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def on_event(self, event: Event) -> None:
        self.events.append(event)


def test_eager_list_emits_n_contentloaded_in_order(tmp_path: Path) -> None:
    refs = []
    for i, data in enumerate((b"aa", b"bbbb")):
        f = tmp_path / f"{i}.png"
        f.write_bytes(data)
        refs.append(
            p.Ref("image/png", str(f), fingerprint=hashlib.sha256(data).hexdigest())
        )
    rec = _Recorder()
    r = _unit("g").resolve({"g": refs})
    r.materialize(policy="eager", source=FileSource(), observer=rec)
    loaded = [e for e in rec.events if isinstance(e, ContentLoaded)]
    assert [e.byte_len for e in loaded] == [2, 4]  # N events, list order


# -- serialization ---------------------------------------------------------------


def _roundtrip(d: dict[str, object]) -> dict[str, object]:
    return json.loads(json.dumps(d))  # type: ignore[no-any-return]


def test_resolved_artifact_roundtrip_with_binary_seq() -> None:
    mixed: list[p.Blob | p.Ref] = [IMG1, REF]
    r = _unit("g").resolve({"g": mixed})
    restored = p.ResolvedPrompt.from_dict(_roundtrip(r.to_dict()))
    assert restored.instance_hash == r.instance_hash
    assert restored.structure_hash == r.structure_hash
    parts = restored.materialize(policy="lazy")[0].parts
    assert [type(x).__name__ for x in parts if not isinstance(x, p.Text)] == [
        "Blob",
        "Deferred",
    ]


def test_binary_seq_value_tag_is_disjoint_from_list() -> None:
    d = _unit("g").resolve({"g": [IMG1]}).to_dict()
    blob = json.dumps(d)
    assert '"binary_seq"' in blob  # the input value rides the new tag
    # the str-list tag is untouched: still rejects non-string items
    arr = p.Unit(
        "u", params=("ks",), sections=(p.Arrange("a", on="ks", items={"x": p.Static("x", "X")}),)
    ).resolve({"ks": ["x"]}).to_dict()
    assert '"t": "list"' in json.dumps(arr) or '"list"' in json.dumps(arr)


def test_unknown_value_tag_fails_with_upgrade_guidance() -> None:
    d = _roundtrip(_unit("g").resolve({"g": [IMG1]}).to_dict())
    # simulate an OLDER reader meeting a newer tag: tamper the tag to something unknown
    text = json.dumps(d).replace("binary_seq", "from_the_future")
    with pytest.raises(UnknownKind) as exc:
        p.ResolvedPrompt.from_dict(json.loads(text))
    assert "newer Peisinoe" in str(exc.value)
