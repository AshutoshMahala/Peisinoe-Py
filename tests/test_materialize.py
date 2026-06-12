"""Phase 4 — materialization: joiners, policies, sources, the worked example."""

from __future__ import annotations

import hashlib

import pytest

from peisinoe_core.content import Blob, Input, Ref, Text
from peisinoe_core.errors import ContentLoadError, FingerprintMismatch, NotTextOnly
from peisinoe_core.materialize import Deferred, Message
from peisinoe_core.sections import Param, Select, Static
from peisinoe_core.sources import FileSource
from peisinoe_core.unit import Assembly, MessageSpec, Unit


def test_joiner_variants() -> None:
    def u(joiner: str) -> Unit:
        return Unit("u", sections=(Static("a", "A"), Static("b", "B")), joiner=joiner)

    assert u("\n\n").resolve({}).materialize_text() == "A\n\nB"
    assert u("\n").resolve({}).materialize_text() == "A\nB"
    assert u("").resolve({}).materialize_text() == "AB"
    assert u(" | ").resolve({}).materialize_text() == "A | B"


def test_empty_parts_dropped_no_doubled_separator() -> None:
    opt = Select(
        "opt",
        on="flag",
        cases={"on": Static("o", "O"), "off": Static("z", Text(""))},
        default="off",
    )
    u = Unit("u", params=("flag",), sections=(Static("a", "A"), opt, Static("b", "B")), joiner="\n")
    assert u.resolve({"flag": "off"}).materialize_text() == "A\nB"
    assert u.resolve({"flag": "on"}).materialize_text() == "A\nO\nB"


def test_part_order_preserved_around_non_text() -> None:
    blob = Blob("image/png", b"\x89PNG")
    u = Unit(
        "u",
        params=("img",),
        sections=(Static("a", "A"), Static("pic", Input("img")), Static("b", "B")),
    )
    msg = u.resolve({"img": blob}).materialize(policy="eager")[0]
    kinds = [type(p).__name__ for p in msg.parts]
    assert kinds == ["Text", "Blob", "Text"]
    assert msg.parts[0] == Text("A")
    assert msg.parts[2] == Text("B")


def test_eager_loads_ref_lazy_defers(tmp_path: object) -> None:
    data = b"\x89PNG\r\n binary"
    fp = hashlib.sha256(data).hexdigest()
    f = tmp_path / "x.png"  # type: ignore[operator]
    f.write_bytes(data)
    ref = Ref("image/png", str(f), fingerprint=fp)
    u = Unit("u", params=("img",), sections=(Static("pic", Input("img")),))
    r = u.resolve({"img": ref})

    # eager → loaded Blob
    eager = r.materialize(policy="eager")[0].parts[0]
    assert isinstance(eager, Blob)
    assert eager.data == data

    # lazy → Deferred, loads on demand, idempotent
    lazy = r.materialize(policy="lazy")[0].parts[0]
    assert isinstance(lazy, Deferred)
    assert not lazy.loaded
    blob1 = lazy.load(FileSource())
    blob2 = lazy.load(FileSource())
    assert blob1 is blob2  # idempotent
    assert lazy.loaded


def test_filesource_fingerprint_mismatch(tmp_path: object) -> None:
    f = tmp_path / "x.bin"  # type: ignore[operator]
    f.write_bytes(b"actual")
    ref = Ref("application/octet-stream", str(f), fingerprint="0" * 64)
    with pytest.raises(FingerprintMismatch):
        FileSource().open(ref)


def test_filesource_missing_file() -> None:
    with pytest.raises(ContentLoadError):
        FileSource().open(Ref("text/plain", "/no/such/file.xyz"))


def test_materialize_text_rejects_non_text() -> None:
    u = Unit("u", params=("img",), sections=(Static("pic", Input("img")),))
    r = u.resolve({"img": Blob("image/png", b"x")})
    with pytest.raises(NotTextOnly):
        r.materialize_text()


def test_materialization_does_not_change_hashes() -> None:
    u = Unit("u", params=("name",), sections=(Static("s", Text("Hi {{name}}")),))
    r = u.resolve({"name": "Ada"})
    s_before, i_before = r.structure_hash, r.instance_hash
    r.materialize(policy="eager")
    r.materialize(policy="lazy")
    assert r.structure_hash == s_before
    assert r.instance_hash == i_before


def test_invalid_policy() -> None:
    r = Unit("u", sections=(Static("s", "x"),)).resolve({})
    with pytest.raises(ValueError):
        r.materialize(policy="turbo")


def test_worked_example(tmp_path: object) -> None:
    # CORE_DESIGN.md §10, adapted: system unit with heading, a Select on tier,
    # and an image Input; one-message assembly; resolve pro; materialize lazy.
    img_bytes = b"\x89PNG fake"
    fp = hashlib.sha256(img_bytes).hexdigest()
    f = tmp_path / "arch.png"  # type: ignore[operator]
    f.write_bytes(img_bytes)
    diagram = Ref("image/png", str(f), fingerprint=fp)

    rules = Select(
        "rules",
        on="tier",
        cases={
            "free": Static("free", "Basic rules: be brief."),
            "pro": Static("pro", Text("Extended rules, limit {{limit}}.")),
        },
    )
    system = Unit(
        "SystemPrompt",
        params=("tier", "username", "diagram", Param("limit", default="10")),
        sections=(
            Static("heading", Text("You assist {{username}}.")),
            rules,
            Static("diagram", Input("diagram")),
        ),
    )
    chat = Assembly(
        "support",
        messages=(
            MessageSpec(
                "system",
                system,
                bind={"tier": "{{tier}}", "username": "{{username}}", "diagram": "{{diagram}}"},
            ),
        ),
    )

    # full_version is the opt-in whole-design id
    assert chat.full_version()

    r = chat.resolve({"tier": "pro", "username": "Ada", "diagram": diagram})
    assert r.selections == {"[0:system] SystemPrompt > rules": "pro"}

    msgs = r.materialize(policy="lazy")
    assert len(msgs) == 1
    msg: Message = msgs[0]
    assert msg.role == "system"
    # text collapses with the unit joiner; the image stays a Deferred
    assert msg.parts[0] == Text("You assist Ada.\n\nExtended rules, limit 10.")
    assert isinstance(msg.parts[1], Deferred)
    assert msg.parts[1].load(FileSource()).data == img_bytes
