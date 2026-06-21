"""Build-time validation collects ALL configuration problems in one pass.

A single problem still raises its specific type; several aggregate into one
BuildValidationError (so authoring a template surfaces every mistake at once).
"""

from __future__ import annotations

import pytest

import peisinoe_core as p


def test_single_build_problem_raises_specific_type() -> None:
    with pytest.raises(p.errors.UndeclaredPlaceholder):
        p.Unit("U", params=("name",), sections=(p.Static("a", p.Text("{{nme}}")),))


def test_all_undeclared_placeholders_reported_together() -> None:
    with pytest.raises(p.errors.BuildValidationError) as ei:
        p.Unit(
            "U",
            params=("name",),
            sections=(
                p.Static("a", p.Text("{{nme}} and {{naem}}")),  # two typos
                p.Static("b", p.Text("{{xyz}}")),               # another
            ),
        )
    assert len(ei.value.problems) == 3


def test_aggregates_across_nested_branches() -> None:
    with pytest.raises(p.errors.BuildValidationError) as ei:
        p.Unit(
            "U",
            params=("tier",),
            sections=(
                p.Select(
                    "s",
                    on="teir",  # typo on the select param
                    cases={"a": p.Static("a", p.Text("{{x}}"))},  # undeclared x inside the case
                    default="a",
                ),
            ),
        )
    assert len(ei.value.problems) == 2


def test_build_problems_carry_hints() -> None:
    with pytest.raises(p.errors.BuildValidationError) as ei:
        p.Unit(
            "U",
            params=("username", "limit"),
            sections=(p.Static("a", p.Text("{{usernam}} {{limt}}")),),
        )
    msg = str(ei.value)
    assert "did you mean 'username'?" in msg
    assert "did you mean 'limit'?" in msg


def test_duplicate_section_collected_with_scope_problems() -> None:
    with pytest.raises(p.errors.BuildValidationError) as ei:
        p.Unit(
            "U",
            params=("name",),
            sections=(
                p.Static("dup", p.Text("{{name}}")),
                p.Static("dup", p.Text("{{bad}}")),  # duplicate name + undeclared 'bad'
            ),
        )
    kinds = sorted(type(pr).__name__ for pr in ei.value.problems)
    assert kinds == ["DuplicateSection", "UndeclaredPlaceholder"]
