"""Datasets, cross-semantics, and the new scorers — 2b-1, pure (no model)."""

from __future__ import annotations

import pytest

import peisinoe_core as p
from peisinoe_tools.evals import (
    AllOf,
    AnyOf,
    Contains,
    Cross,
    Equals,
    EvalPlan,
    EvalSpec,
    ModelOutput,
    Not,
    Row,
    ScoreContext,
    SimulatedModel,
    Target,
    Unmatched,
    Verdict,
    from_records,
    plan,
    run_dataset,
)


def tiered_unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("tier", "name"),
        sections=(
            p.Static("intro", "Hi {{name}}.", tags=("smoke",)),
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief"),
                    "pro": p.Static("pp", "detailed", tags=("safety",)),
                },
                default="free",
            ),
        ),
    )


SMOKE = EvalSpec("smoke", Target(all_of=("smoke",)), Contains("Hi"))  # targets all configs


def _sh(pl: EvalPlan, case: str) -> str:
    return next(c.structure_hash for c in pl.reachable if c.selections["U > rules"] == case)


# --- from_records -----------------------------------------------------------


def test_from_records_flat_and_explicit() -> None:
    rows = from_records([{"name": "Ada", "expected": "hi"}, {"inputs": {"name": "Bob"}, "id": "b"}])
    assert rows[0].id == "0"
    assert rows[0].inputs == {"name": "Ada"}
    assert rows[0].expected == "hi"
    assert rows[1].id == "b"
    assert rows[1].inputs == {"name": "Bob"}


def test_from_records_reserves_mocks() -> None:
    row = from_records([{"name": "Ada", "mocks": {"search": "stub"}}])[0]
    assert row.inputs == {"name": "Ada"}  # mocks did NOT leak into inputs
    assert row.mocks == {"search": "stub"}


# --- cross-semantics --------------------------------------------------------


def test_partial_rows_cross_all_targeted_variants() -> None:
    pl = plan(tiered_unit(), [SMOKE])  # 2 tasks: free, pro
    rows = from_records([{"name": "Ada"}, {"name": "Bob"}])  # partial (content only)
    run_result = run_dataset(tiered_unit(), pl, rows, SimulatedModel.echo())
    assert len(run_result.results) == 4  # 2 variants x 2 rows
    assert run_result.unmatched == ()
    assert all(r.score.verdict is Verdict.PASS for r in run_result.results)


def test_full_row_pins_one_variant() -> None:
    pl = plan(tiered_unit(), [SMOKE])
    rows = from_records([{"tier": "pro", "name": "Ada"}])  # full row sets the branch
    run_result = run_dataset(tiered_unit(), pl, rows, SimulatedModel.echo())
    assert len(run_result.results) == 1
    assert run_result.results[0].structure_hash == _sh(pl, "pro")


def test_pinned_mode_one_run_per_row() -> None:
    pl = plan(tiered_unit(), [SMOKE])
    # PINNED needs each row to determine its variant (a Select case-default is not a param default)
    rows = from_records([{"tier": "free", "name": "Ada"}, {"tier": "pro", "name": "Bob"}])
    run_result = run_dataset(tiered_unit(), pl, rows, SimulatedModel.echo(), cross=Cross.PINNED)
    assert len(run_result.results) == 2  # one each, no cross
    by_row = {r.row_id: r.structure_hash for r in run_result.results}
    assert by_row["0"] == _sh(pl, "free")
    assert by_row["1"] == _sh(pl, "pro")


def test_unmatched_no_targeted_variant() -> None:
    safety = EvalSpec("safety", Target(all_of=("safety",)), Contains("Hi"))  # targets pro only
    pl = plan(tiered_unit(), [safety])
    rows = from_records([{"tier": "free", "name": "Ada"}])  # resolves free, which no spec targets
    run_result = run_dataset(tiered_unit(), pl, rows, SimulatedModel.echo(), cross=Cross.PINNED)
    assert run_result.results == ()
    assert run_result.unmatched == (Unmatched("0", "no-targeted-variant"),)


def test_unmatched_unresolved_distinguishes_bad_rows() -> None:
    pl = plan(tiered_unit(), [SMOKE])
    rows = from_records([{"tier": "free", "naem": "Ada"}])  # typo'd input → never resolves
    run_result = run_dataset(tiered_unit(), pl, rows, SimulatedModel.echo())
    assert run_result.results == ()
    assert run_result.unmatched == (Unmatched("0", "unresolved"),)


# --- expected / prelude -----------------------------------------------------


def test_equals_uses_row_expected() -> None:
    unit = p.Unit("U", params=("name",), sections=(p.Static("body", "Q {{name}}", tags=("t",)),))
    spec = EvalSpec("exact", Target(all_of=("t",)), Equals())
    pl = plan(unit, [spec], domains={"name": ["x"]})
    rows = from_records([{"name": "x", "expected": "yes"}, {"name": "y", "expected": "no"}])
    model = SimulatedModel.fixed(ModelOutput.from_text("yes"))
    verdicts = {r.row_id: r.score.verdict for r in run_dataset(unit, pl, rows, model).results}
    assert verdicts["0"] is Verdict.PASS
    assert verdicts["1"] is Verdict.FAIL


def test_prelude_is_prepended_to_the_prompt() -> None:
    unit = p.Unit("U", params=("name",), sections=(p.Static("body", "ask {{name}}", tags=("t",)),))
    spec = EvalSpec("primed", Target(all_of=("t",)), Contains("PRIOR turn"))
    pl = plan(unit, [spec], domains={"name": ["x"]})
    prelude = (p.Message("user", (p.Text("PRIOR turn"),)),)
    rows = [Row(id="r", inputs={"name": "x"}, prelude=prelude)]
    result = run_dataset(unit, pl, rows, SimulatedModel.echo()).results[0]
    assert result.score.verdict is Verdict.PASS
    assert "PRIOR turn" in result.output.text


# --- combinators ------------------------------------------------------------


def test_not_inverts() -> None:
    ctx = ScoreContext(output=ModelOutput.from_text("hello"))
    assert Not(Contains("hello")).score(ctx).verdict is Verdict.FAIL
    assert Not(Contains("zzz")).score(ctx).verdict is Verdict.PASS


def test_allof_anyof() -> None:
    ctx = ScoreContext(output=ModelOutput.from_text("hello world"))
    assert AllOf(Contains("hello"), Contains("world")).score(ctx).verdict is Verdict.PASS
    assert AllOf(Contains("hello"), Contains("zzz")).score(ctx).verdict is Verdict.FAIL
    assert AnyOf(Contains("zzz"), Contains("world")).score(ctx).verdict is Verdict.PASS
    assert AnyOf(Contains("zzz"), Contains("qqq")).score(ctx).verdict is Verdict.FAIL


def test_combinator_identity_is_content_addressed() -> None:
    assert Not(Contains("x")).identity == {"not": {"contains": "x"}}
    assert AllOf(Contains("x"), Contains("y")).identity == {
        "all": [{"contains": "x"}, {"contains": "y"}]
    }


def test_empty_combinators_rejected() -> None:
    with pytest.raises(ValueError, match="at least one scorer"):
        AllOf()
    with pytest.raises(ValueError, match="at least one scorer"):
        AnyOf()
