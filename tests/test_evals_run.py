"""Runtime, scoring, and the runner — executing a plan against a simulated model."""

from __future__ import annotations

import peisinoe_core as p
from peisinoe_tools.evals import (
    Contains,
    EvalSpec,
    ModelOutput,
    Regex,
    Score,
    ScoreContext,
    SimulatedModel,
    Step,
    Target,
    ToolCall,
    ToolCalled,
    Usage,
    Validate,
    Verdict,
    eval_spec_hash,
    plan,
    run,
)


def greet_unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("name",),
        sections=(p.Static("body", "Hello {{name}}.", tags=("greet",)),),
    )


# --- runtime types ----------------------------------------------------------


def test_model_output_text_is_a_convenience() -> None:
    out = ModelOutput.from_text("hi there")
    assert out.text == "hi there"


def test_model_output_is_not_text_only() -> None:
    blob = p.Blob("image/png", b"\x89PNG")
    out = ModelOutput(content=(p.Text("see:"), blob), tool_calls=(ToolCall("render"),))
    assert out.text == "see:"  # the text convenience ignores the binary part
    assert any(isinstance(part, p.Blob) for part in out.content)


def test_transcript_and_usage_are_optional() -> None:
    out = ModelOutput(
        transcript=(Step("assistant", content=(p.Text("hi"),)),),
        usage=Usage(latency_ms=12.0, total_tokens=7),
    )
    assert out.transcript[0].role == "assistant"
    assert out.usage.latency_ms == 12.0


# --- scorers ----------------------------------------------------------------


def test_contains_and_regex() -> None:
    ctx = ScoreContext(output=ModelOutput.from_text("order 123 shipped"))
    assert Contains("shipped").score(ctx).verdict is Verdict.PASS
    assert Contains("cancelled").score(ctx).verdict is Verdict.FAIL
    assert Regex(r"\d+").score(ctx).verdict is Verdict.PASS
    assert Regex(r"zzz").score(ctx).verdict is Verdict.FAIL


def test_tool_called() -> None:
    out = ModelOutput(tool_calls=(ToolCall("search", {"q": "x"}),))
    assert ToolCalled("search").score(ScoreContext(output=out)).verdict is Verdict.PASS
    assert ToolCalled("browse").score(ScoreContext(output=out)).verdict is Verdict.FAIL


def test_validate_adapts_a_byo_validator() -> None:
    scorer = Validate(lambda ctx: "ok" in ctx.output.text, key="has-ok:v1")
    assert scorer.identity == {"validate": "has-ok:v1"}
    assert scorer.score(ScoreContext(output=ModelOutput.from_text("ok!"))).verdict is Verdict.PASS
    assert scorer.score(ScoreContext(output=ModelOutput.from_text("no"))).verdict is Verdict.FAIL


# --- scorer ↔ identity binding ----------------------------------------------


def test_scorer_identity_flows_into_eval_spec_hash() -> None:
    a = EvalSpec("m", Target(all_of=("greet",)), Contains("x"))
    b = EvalSpec("m", Target(all_of=("greet",)), Contains("y"))
    c = EvalSpec("m", Target(all_of=("greet",)), Contains("x"))
    assert eval_spec_hash(a) == eval_spec_hash(c)
    assert eval_spec_hash(a) != eval_spec_hash(b)
    # the Scorer's *identity* is hashed, so it equals the equivalent bare-data identity
    bare = EvalSpec("m", Target(all_of=("greet",)), {"contains": "x"})
    assert eval_spec_hash(a) == eval_spec_hash(bare)


# --- the runner -------------------------------------------------------------


def test_run_scores_each_task() -> None:
    spec = EvalSpec("greets", Target(all_of=("greet",)), Contains("Ada"))
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    results = run(greet_unit(), pl, SimulatedModel.echo())
    assert len(results) == 1
    result = results[0]
    assert result.metric == "greets"
    assert result.output.text == "Hello Ada."
    assert result.score.verdict is Verdict.PASS
    assert result.structure_hash == pl.tasks[0].config.structure_hash


def test_run_fail_verdict() -> None:
    spec = EvalSpec("greets", Target(all_of=("greet",)), Contains("Bob"))
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    assert run(greet_unit(), pl, SimulatedModel.echo())[0].score.verdict is Verdict.FAIL


def test_run_records_model_error() -> None:
    def boom(_messages: object) -> ModelOutput:
        raise RuntimeError("model down")

    spec = EvalSpec("greets", Target(all_of=("greet",)), Contains("Ada"))
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    result = run(greet_unit(), pl, SimulatedModel(boom))[0]
    assert result.score.verdict is Verdict.ERROR
    assert "model down" in str(result.score.detail["error"])


def test_run_records_scorer_error() -> None:
    class BoomScorer:
        @property
        def identity(self) -> dict[str, int]:
            return {"boom": 1}

        def score(self, ctx: ScoreContext) -> Score:
            raise ValueError("scorer bad")

    spec = EvalSpec("greets", Target(all_of=("greet",)), BoomScorer())
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    result = run(greet_unit(), pl, SimulatedModel.echo())[0]
    assert result.score.verdict is Verdict.ERROR
    assert "scorer bad" in str(result.score.detail["error"])


def test_run_skips_bare_identity_scorer() -> None:
    spec = EvalSpec("greets", Target(all_of=("greet",)), "judge:v1")
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    result = run(greet_unit(), pl, SimulatedModel.echo())[0]
    assert result.score.verdict is Verdict.SKIP


def test_run_normalizes_score_metric_to_spec_metric() -> None:
    # Contains defaults its metric to "contains"; the spec's "greets" is authoritative
    spec = EvalSpec("greets", Target(all_of=("greet",)), Contains("Ada"))
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    result = run(greet_unit(), pl, SimulatedModel.echo())[0]
    assert result.metric == "greets"
    assert result.score.metric == "greets"  # normalized, not the scorer's "contains"


def test_run_guards_against_mismatched_template() -> None:
    other = p.Unit(  # same param, different body → different structure_hash
        "U",
        params=("name",),
        sections=(p.Static("body", "Hi {{name}}!", tags=("greet",)),),
    )
    spec = EvalSpec("greets", Target(all_of=("greet",)), Contains("Ada"))
    pl = plan(greet_unit(), [spec], domains={"name": ["Ada"]})
    result = run(other, pl, SimulatedModel.echo())[0]  # WRONG template for this plan
    assert result.score.verdict is Verdict.ERROR
    assert "mismatch" in str(result.score.detail["error"])
