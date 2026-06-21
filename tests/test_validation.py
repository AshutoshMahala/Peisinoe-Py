"""Input validation collects ALL problems in one pass (no re-run-to-find-next).

A single problem still raises its specific error; several aggregate into one
InputValidationError carrying each as a structured sub-error.
"""

from __future__ import annotations

import pytest

import peisinoe_core as p


def _unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("name", "count", p.Param("tone", default="plain")),
        sections=(p.Static("s", p.Text("{{name}} {{count}} {{tone}}")),),
    )


def test_single_problem_raises_its_specific_type() -> None:
    # one mistake → the specific, familiar error (not the aggregate)
    with pytest.raises(p.errors.MissingInput):
        _unit().resolve({"count": 1})  # only `name` missing


def test_all_missing_reported_together() -> None:
    with pytest.raises(p.errors.InputValidationError) as ei:
        _unit().resolve({})  # name AND count missing
    msg = str(ei.value)
    assert "'name'" in msg and "'count'" in msg
    assert len(ei.value.problems) == 2


def test_missing_unknown_and_wrong_type_in_one_pass() -> None:
    with pytest.raises(p.errors.InputValidationError) as ei:
        _unit().resolve({"nme": "x", "count": 3.5})  # unknown nme, float count, missing name
    kinds = {type(pr).__name__ for pr in ei.value.problems}
    assert kinds == {"UnknownInput", "InvalidInputType", "MissingInput"}
    # the unknown key still gets its "did you mean" hint
    assert "did you mean 'name'?" in str(ei.value)


def test_optional_omitted_is_not_a_problem() -> None:
    # `tone` has a default → omitting it is fine, not reported
    assert _unit().resolve({"name": "A", "count": 1}).materialize_text() == "A 1 plain"


def test_assembly_missing_inputs_reported_at_entry() -> None:
    inner = p.Unit("I", params=("a", "b"), sections=(p.Static("s", p.Text("{{a}}{{b}}")),))
    asm = p.Assembly(
        "A", messages=(p.MessageSpec("system", inner, bind={"a": "{{a}}", "b": "{{b}}"}),)
    )
    with pytest.raises(p.errors.InputValidationError) as ei:
        asm.resolve({})  # both a and b missing
    assert len(ei.value.problems) == 2


def test_required_inputs_introspection() -> None:
    u = p.Unit(
        "U",
        params=("a", p.Param("b", default="x"), "c"),
        sections=(p.Static("s", p.Text("{{a}}{{b}}{{c}}")),),
    )
    assert u.required_inputs() == ["a", "c"]  # only the no-default params

    inner = p.Unit("I", params=("x",), sections=(p.Static("s", p.Text("{{x}}")),))
    asm = p.Assembly("A", messages=(p.MessageSpec("user", inner, bind={"x": "{{topic}}"}),))
    assert asm.required_inputs() == ["topic"]
