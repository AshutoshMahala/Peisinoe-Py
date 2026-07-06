"""Phase 2 — sections, units, assemblies, build validation, full_version."""

from __future__ import annotations

import pytest

from peisinoe_core.content import Input, Ref, Text
from peisinoe_core.errors import (
    DuplicateSection,
    UnboundChildParam,
    UndeclaredPlaceholder,
    UnhashableContent,
    UnknownCaseDefault,
)
from peisinoe_core.sections import Child, Param, Select, Static
from peisinoe_core.unit import Assembly, MessageSpec, Unit


def test_static_string_sugar() -> None:
    s = Static("rules", "be brief")
    assert s.parts == (Text("be brief"),)
    assert Static("rules", "be brief").sha == s.sha


def test_static_requires_a_part() -> None:
    with pytest.raises(ValueError):
        Static("empty")


def test_select_default_must_name_a_case() -> None:
    with pytest.raises(UnknownCaseDefault):
        Select("rules", on="tier", cases={"free": Static("f", "x")}, default="pro")


def test_select_sha_case_order_irrelevant() -> None:
    a = Select("r", on="t", cases={"free": Static("f", "x"), "pro": Static("p", "y")})
    b = Select("r", on="t", cases={"pro": Static("p", "y"), "free": Static("f", "x")})
    assert a.sha == b.sha


def test_child_bind_coverage() -> None:
    child = Unit("child", params=("a", Param("b", default="1")))
    # 'a' required, 'b' optional → binding 'a' is enough
    Child("c", child, bind={"a": "x"})
    with pytest.raises(UnboundChildParam):
        Child("c", child, bind={})  # missing required 'a'
    with pytest.raises(UnboundChildParam):
        Child("c", child, bind={"a": "x", "z": "1"})  # unknown 'z'


def test_unit_duplicate_section() -> None:
    with pytest.raises(DuplicateSection):
        Unit("u", sections=(Static("dup", "x"), Static("dup", "y")))


def test_undeclared_placeholder_in_text_is_literal() -> None:
    # scoped substitution: {{b}} is not declared -> literal content, not an error
    u = Unit("u", params=("a",), sections=(Static("s", Text("hello {{b}} {{a}}")),))
    assert u.resolve({"a": "x"}).materialize_text() == "hello {{b}} x"


def test_raw_text_placeholder_not_validated() -> None:
    # raw text is never substituted, so its {{b}} is literal and allowed
    u = Unit("u", sections=(Static("s", Text("literal {{b}}", raw=True)),))
    assert u.sha


def test_unit_undeclared_input_and_select_on() -> None:
    with pytest.raises(UndeclaredPlaceholder):
        Unit("u", sections=(Static("s", Input("photo")),))
    with pytest.raises(UndeclaredPlaceholder):
        Unit("u", sections=(Select("r", on="tier", cases={"free": Static("f", "x")}),))


def test_full_version_reflects_branches_and_joiner() -> None:
    def make(case_text: str = "y", joiner: str = "\n\n", order_swap: bool = False) -> Unit:
        rules = Select(
            "rules",
            on="tier",
            cases={"free": Static("f", "x"), "pro": Static("p", case_text)},
        )
        head = Static("head", "H")
        secs = (rules, head) if order_swap else (head, rules)
        return Unit("u", params=("tier",), sections=secs, joiner=joiner)

    base = make().full_version()
    assert make().full_version() == base  # deterministic
    assert make(case_text="z").full_version() != base  # untaken-branch edit shows
    assert make(joiner="\n").full_version() != base  # joiner is template material
    assert make(order_swap=True).full_version() != base  # section order matters


def test_full_version_needs_fingerprints_in_all_branches() -> None:
    rules = Select(
        "rules",
        on="tier",
        cases={
            "free": Static("f", "x"),
            "pro": Static("p", Ref("image/png", "s3://b/x.png")),  # no fingerprint
        },
    )
    u = Unit("u", params=("tier",), sections=(rules,))
    with pytest.raises(UnhashableContent):
        u.full_version()


def test_param_default_in_sha() -> None:
    a = Unit("u", params=(Param("limit", default="10"),))
    b = Unit("u", params=(Param("limit", default="20"),))
    c = Unit("u", params=("limit",))
    assert a.sha != b.sha
    assert a.sha != c.sha


def test_enumerate_selections() -> None:
    rules = Select("rules", on="tier", cases={"free": Static("f", "x"), "pro": Static("p", "y")})
    fmt = Select("fmt", on="fmt", cases={"json": Static("j", "{}"), "yaml": Static("y", "—")})
    u = Unit("u", params=("tier", "fmt"), sections=(rules, fmt))
    combos = list(u.enumerate_selections())
    assert len(combos) == 4
    assert {"u > rules": "free", "u > fmt": "json"} in combos


def test_assembly_basics() -> None:
    sys_u = Unit("Sys", params=("name",), sections=(Static("h", Text("Hi {{name}}")),))
    asm = Assembly("chat", messages=(MessageSpec("system", sys_u, bind={"name": "{{name}}"}),))
    assert asm.full_version() == asm.sha
    with pytest.raises(ValueError):
        Assembly("empty", messages=())
    # roles are free labels now (§4.4): any string, or None for a role-less message
    assert MessageSpec("robot", sys_u, bind={"name": "x"}).role == "robot"
    assert MessageSpec(None, sys_u, bind={"name": "x"}).role is None


def test_section_maps_are_read_only() -> None:
    # cases/items/bind are frozen: mutating after .sha is cached would
    # silently detach the identity from the content.
    from peisinoe_core.sections import Arrange

    sel = Select("r", on="t", cases={"free": Static("f", "x")}, default="free")
    arr = Arrange("a", on="t", items={"one": Static("o", "x")})
    child = Child("c", Unit("u", params=("who",), sections=(Static("s", "{{who}}"),)),
                  bind={"who": "x"})
    spec = MessageSpec("system", Unit("m", sections=(Static("s", "hi"),)))
    for mapping, key in (
        (sel.cases, "pro"),
        (arr.items, "two"),
        (child.bind, "who"),
        (spec.bind, "who"),
    ):
        with pytest.raises(TypeError):
            mapping[key] = Static("n", "y")  # type: ignore[index]


def test_duplicate_param_is_a_coded_error() -> None:
    from peisinoe_core.errors import DuplicateParam

    with pytest.raises(DuplicateParam) as exc:
        Unit("u", params=("a", "a"))
    assert exc.value.diagnostic is not None
    assert str(exc.value.diagnostic.code).startswith("peisinoe:E.Build.Input.")
