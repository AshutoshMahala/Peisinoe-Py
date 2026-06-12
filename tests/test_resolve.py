"""Phase 3 — resolution: scoping, selection, binding, substitution, hashes."""

from __future__ import annotations

import subprocess
import sys

import pytest

from peisinoe_core.content import Blob, Input, Ref, Text
from peisinoe_core.errors import (
    InvalidInputType,
    MissingInput,
    NoCaseMatched,
    PlaceholderTypeError,
    UnhashableContent,
    UnknownInput,
    UnselectableInput,
)
from peisinoe_core.resolve import RInput, RText, RUnit
from peisinoe_core.sections import Child, Param, Select, Static
from peisinoe_core.unit import Unit


def _texts(rp: object) -> list[str]:
    """Collect substituted text values from a ResolvedPrompt, in order."""
    out: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, RUnit):
            for c in node.children:
                walk(c)
        elif isinstance(node, RText):
            out.append(node.value)
        elif isinstance(node, RInput) and isinstance(node.node, RText):
            out.append(node.node.value)

    for _role, root in rp.messages:  # type: ignore[attr-defined]
        walk(root)
    return out


def test_substitution_and_structure_vs_instance() -> None:
    u = Unit("u", params=("name",), sections=(Static("s", Text("Hello {{name}}")),))
    a = u.resolve({"name": "Ada"})
    b = u.resolve({"name": "Bob"})
    assert _texts(a) == ["Hello Ada"]
    # structure_hash is stable across input values; instance_hash is not.
    assert a.structure_hash == b.structure_hash
    assert a.instance_hash != b.instance_hash


def test_raw_text_not_substituted() -> None:
    u = Unit("u", sections=(Static("s", Text("literal {{x}}", raw=True)),))
    r = u.resolve({})
    assert _texts(r) == ["literal {{x}}"]


def test_select_branch_changes_structure() -> None:
    rules = Select("rules", on="tier", cases={"free": Static("f", "F"), "pro": Static("p", "P")})
    u = Unit("u", params=("tier",), sections=(rules,))
    free = u.resolve({"tier": "free"})
    pro = u.resolve({"tier": "pro"})
    assert free.structure_hash != pro.structure_hash
    assert free.selections == {"u > rules": "free"}
    assert _texts(pro) == ["P"]


def test_select_int_matches_string_case() -> None:
    s = Select("n", on="n", cases={"10": Static("a", "ten"), "20": Static("b", "twenty")})
    u = Unit("u", params=("n",), sections=(s,))
    assert _texts(u.resolve({"n": 10})) == ["ten"]  # int 10 matches case "10"
    assert _texts(u.resolve({"n": "20"})) == ["twenty"]


def test_select_default_and_no_match() -> None:
    s = Select("r", on="t", cases={"a": Static("a", "A")}, default="a")
    u = Unit("u", params=("t",), sections=(s,))
    assert _texts(u.resolve({"t": "zzz"})) == ["A"]  # falls to default
    s2 = Select("r", on="t", cases={"a": Static("a", "A")})
    u2 = Unit("u", params=("t",), sections=(s2,))
    with pytest.raises(NoCaseMatched):
        u2.resolve({"t": "zzz"})


def test_offpath_ref_does_not_block_structure_hash() -> None:
    rules = Select(
        "rules",
        on="tier",
        cases={
            "free": Static("f", "F"),
            "pro": Static("p", Ref("image/png", "s3://b/x.png")),  # no fingerprint
        },
    )
    u = Unit("u", params=("tier",), sections=(rules,))
    # free path has no Ref → structure_hash computes fine
    assert u.resolve({"tier": "free"}).structure_hash
    # pro path hits the un-fingerprinted Ref → unhashable
    with pytest.raises(UnhashableContent):
        _ = u.resolve({"tier": "pro"}).structure_hash


def test_defaults_applied_and_overridden() -> None:
    u = Unit(
        "u",
        params=(Param("limit", default="10"),),
        sections=(Static("s", Text("limit {{limit}}")),),
    )
    assert _texts(u.resolve({})) == ["limit 10"]
    assert _texts(u.resolve({"limit": "5"})) == ["limit 5"]


def test_child_scope_is_lexical() -> None:
    child = Unit("child", params=("a",), sections=(Static("s", Text("a={{a}}")),))
    # parent binds child.a from its own param 'x'; child cannot see 'x' itself
    parent = Unit(
        "parent",
        params=("x",),
        sections=(Child("c", child, bind={"a": "{{x}}"}),),
    )
    r = parent.resolve({"x": "Z"})
    assert _texts(r) == ["a=Z"]


def test_binary_forwarding_vs_embedded() -> None:
    blob = Blob("image/png", b"\x89PNG")
    # whole-string forward: binary flows into a child's Input hole
    child = Unit("child", params=("photo",), sections=(Static("s", Input("photo")),))
    parent = Unit(
        "p", params=("photo",), sections=(Child("c", child, bind={"photo": "{{photo}}"}),)
    )
    r = parent.resolve({"photo": blob})
    # the blob made it through to the Input hole
    root = r.messages[0][1]
    child_unit = root.children[0]
    assert isinstance(child_unit, RUnit)
    assert isinstance(child_unit.children[0], RInput)

    # embedded placeholder with a binary value is a type error
    bad = Unit("bad", params=("photo",), sections=(Static("s", Text("see {{photo}}")),))
    with pytest.raises(PlaceholderTypeError):
        bad.resolve({"photo": blob})


def test_input_validation_errors() -> None:
    u = Unit("u", params=("a",), sections=(Static("s", Text("{{a}}")),))
    with pytest.raises(UnknownInput):
        u.resolve({"a": "x", "b": "y"})
    with pytest.raises(MissingInput):
        u.resolve({})
    with pytest.raises(InvalidInputType):
        u.resolve({"a": 1.5})
    with pytest.raises(InvalidInputType):
        u.resolve({"a": True})


def test_unselectable_binary_branch_key() -> None:
    s = Select("r", on="t", cases={"a": Static("a", "A")}, default="a")
    u = Unit("u", params=("t",), sections=(s,))
    with pytest.raises(UnselectableInput):
        u.resolve({"t": Blob("image/png", b"x")})


def test_placeholder_unbound_in_bind() -> None:
    child = Unit("child", params=("a",), sections=(Static("s", Text("{{a}}")),))
    # parent declares 'x' but binds child.a from undeclared {{y}} -> build-time error
    from peisinoe_core.errors import UndeclaredPlaceholder

    with pytest.raises(UndeclaredPlaceholder):
        Unit("p", params=("x",), sections=(Child("c", child, bind={"a": "{{y}}"}),))


def test_meta_carries_names_not_values() -> None:
    u = Unit("u", params=("secret",), sections=(Static("s", Text("x {{secret}}")),))
    r = u.resolve({"secret": "p@ssw0rd"})
    meta = r.meta
    assert meta["input_names"] == ["secret"]
    assert "p@ssw0rd" not in repr(meta)
    assert meta["structure_hash"] == r.structure_hash


def test_assembly_resolution_and_roles() -> None:
    sys_u = Unit("Sys", params=("name",), sections=(Static("h", Text("Hi {{name}}")),))
    usr_u = Unit("Usr", params=("q",), sections=(Static("b", Text("Q: {{q}}")),))
    from peisinoe_core.unit import Assembly, MessageSpec

    asm = Assembly(
        "chat",
        messages=(
            MessageSpec("system", sys_u, bind={"name": "{{name}}"}),
            MessageSpec("user", usr_u, bind={"q": "{{q}}"}),
        ),
    )
    r = asm.resolve({"name": "Ada", "q": "why?"})
    roles = [role for role, _ in r.messages]
    assert roles == ["system", "user"]
    assert _texts(r) == ["Hi Ada", "Q: why?"]


def test_instance_hash_stable_across_processes() -> None:
    # Build + resolve the same tree in a subprocess; the hash must match.
    script = (
        "from peisinoe_core.unit import Unit;"
        "from peisinoe_core.sections import Static, Select;"
        "from peisinoe_core.content import Text;"
        "rules=Select('rules',on='tier',"
        "cases={'free':Static('f','F'),'pro':Static('p',Text('P {{name}}'))});"
        "u=Unit('u',params=('tier','name'),sections=(Static('h','Head'),rules));"
        "r=u.resolve({'tier':'pro','name':'Ada'});"
        "print(r.instance_hash); print(r.structure_hash)"
    )
    out = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    ).stdout.split()

    from peisinoe_core.unit import Unit as U2

    rules = Select(
        "rules",
        on="tier",
        cases={"free": Static("f", "F"), "pro": Static("p", Text("P {{name}}"))},
    )
    u = U2("u", params=("tier", "name"), sections=(Static("h", "Head"), rules))
    r = u.resolve({"tier": "pro", "name": "Ada"})
    assert out[0] == r.instance_hash
    assert out[1] == r.structure_hash
