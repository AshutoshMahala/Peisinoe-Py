"""Phase 6 — observer events."""

from __future__ import annotations

import hashlib

import pytest

from peisinoe_core.content import Input, Ref, Text
from peisinoe_core.observe import (
    BranchSelected,
    ContentLoaded,
    Event,
    Materialized,
    ResolveBegan,
    Resolved,
)
from peisinoe_core.sections import Select, Static
from peisinoe_core.sources import FileSource
from peisinoe_core.unit import Unit


class Recorder:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def on_event(self, event: Event) -> None:
        self.events.append(event)


def _unit() -> Unit:
    rules = Select(
        "rules",
        on="tier",
        cases={"free": Static("f", "F"), "pro": Static("p", Text("P {{secret}}"))},
    )
    return Unit(
        "u",
        params=("tier", "secret", "img"),
        sections=(rules, Static("pic", Input("img"))),
    )


def test_event_sequence(tmp_path: object) -> None:
    data = b"bytes-here"
    fp = hashlib.sha256(data).hexdigest()
    f = tmp_path / "i.png"  # type: ignore[operator]
    f.write_bytes(data)
    ref = Ref("image/png", str(f), fingerprint=fp)

    rec = Recorder()
    r = _unit().resolve({"tier": "pro", "secret": "swordfish", "img": ref}, observer=rec)
    r.materialize(policy="eager", source=FileSource(), observer=rec)

    kinds = [type(e).__name__ for e in rec.events]
    assert kinds == ["ResolveBegan", "BranchSelected", "Resolved", "ContentLoaded", "Materialized"]

    began = rec.events[0]
    assert isinstance(began, ResolveBegan)
    assert set(began.input_names) == {"tier", "secret", "img"}

    branch = rec.events[1]
    assert isinstance(branch, BranchSelected)
    assert branch.case_key == "pro"

    loaded = rec.events[3]
    assert isinstance(loaded, ContentLoaded)
    assert loaded.byte_len == len(data)
    assert loaded.media_type == "image/png"

    assert isinstance(rec.events[2], Resolved)
    assert isinstance(rec.events[4], Materialized)


def test_events_carry_no_values_or_bytes(tmp_path: object) -> None:
    data = b"secret-bytes-xyz"
    fp = hashlib.sha256(data).hexdigest()
    f = tmp_path / "i.png"  # type: ignore[operator]
    f.write_bytes(data)
    ref = Ref("image/png", str(f), fingerprint=fp)

    rec = Recorder()
    r = _unit().resolve({"tier": "pro", "secret": "swordfish", "img": ref}, observer=rec)
    r.materialize(policy="eager", source=FileSource(), observer=rec)

    blob = repr(rec.events)
    assert "swordfish" not in blob  # no input values
    assert "secret-bytes" not in blob  # no content bytes


def test_observer_none_is_a_noop() -> None:
    r = _unit().resolve(
        {"tier": "free", "secret": "x", "img": Ref("image/png", "u", fingerprint="a" * 64)}
    )
    assert r.structure_hash  # works without an observer


def test_observer_exceptions_propagate() -> None:
    class Boom:
        def on_event(self, event: Event) -> None:
            raise RuntimeError("observer blew up")

    u = Unit("u", params=("name",), sections=(Static("s", Text("Hi {{name}}")),))
    with pytest.raises(RuntimeError):
        u.resolve({"name": "Ada"}, observer=Boom())
