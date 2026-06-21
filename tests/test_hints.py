"""'Did you mean …?' fuzzy hints for misspelled identifiers (stdlib difflib).

The hint is an additive suffix on the message; the candidate set + suggestions
are also in the structured Diagnostic fields. Only fires on a close match.
"""

from __future__ import annotations

import pytest

import peisinoe_core as p


def test_unknown_input_suggests_param() -> None:
    unit = p.Unit("U", params=("user",), sections=(p.Static("s", p.Text("Hi {{user}}.")),))
    with pytest.raises(p.errors.UnknownInput) as ei:
        unit.resolve({"usr": "Ada", "user": "Ada"})  # only the extra 'usr' is a problem
    assert "did you mean 'user'?" in str(ei.value)


def test_no_suffix_when_nothing_is_close() -> None:
    unit = p.Unit("U", params=("user",), sections=(p.Static("s", p.Text("Hi {{user}}.")),))
    with pytest.raises(p.errors.UnknownInput) as ei:
        unit.resolve({"zzzzz": 1, "user": "Ada"})
    assert "did you mean" not in str(ei.value)


def test_undeclared_placeholder_suggests_at_build() -> None:
    with pytest.raises(p.errors.UndeclaredPlaceholder) as ei:
        p.Unit("U", params=("username",), sections=(p.Static("s", p.Text("Hi {{usernme}}.")),))
    assert "did you mean 'username'?" in str(ei.value)


def test_unknown_arrange_key_suggests_item() -> None:
    unit = p.Unit(
        "U",
        params=("layout",),
        sections=(
            p.Arrange("b", on="layout",
                      items={"intro": p.Static("i", "I"), "rules": p.Static("r", "R")}),
        ),
    )
    with pytest.raises(p.errors.UnknownArrangeKey) as ei:
        unit.resolve({"layout": ["intr"]})
    assert "did you mean 'intro'?" in str(ei.value)


def test_child_bind_typo_suggests_required_param() -> None:
    child = p.Unit("C", params=("region",), sections=(p.Static("s", "x {{region}}"),))
    with pytest.raises(p.errors.UnboundChildParam) as ei:
        p.Unit("P", sections=(p.Child("c", child, bind={"regon": "us"}),))
    assert "did you mean 'region'?" in str(ei.value)


def test_hint_also_in_structured_fields() -> None:
    unit = p.Unit("U", params=("user",), sections=(p.Static("s", p.Text("Hi {{user}}.")),))
    with pytest.raises(p.errors.UnknownInput) as ei:
        unit.resolve({"usr": "Ada", "user": "Ada"})
    fields = ei.value.diagnostic.fields  # type: ignore[union-attr]
    assert fields["candidates"] == ["user"]
    assert fields["suggestions"] == ["user"]
