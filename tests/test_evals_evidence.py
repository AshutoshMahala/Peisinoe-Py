"""Evidence assertions, pairwise comparison, and caching — 2c, pure (no model)."""

from __future__ import annotations

import pytest

import peisinoe_core as p
from peisinoe_tools.evals import (
    Contains,
    EvalSpec,
    InMemoryCache,
    MaxCost,
    MaxLatency,
    MaxTokens,
    ModelOutput,
    NoErrors,
    Not,
    Score,
    ScoreContext,
    SimulatedModel,
    Step,
    StepCount,
    Target,
    ToolCall,
    ToolCalled,
    ToolSequence,
    Usage,
    Verdict,
    eval_spec_hash,
    pairwise,
    plan,
    run,
)

# --- evidence assertions ----------------------------------------------------


def test_usage_assertions() -> None:
    out = ModelOutput(
        content=(p.Text("ok"),),
        usage=Usage(latency_ms=120.0, cost=0.004, total_tokens=50),
    )
    ctx = ScoreContext(output=out)
    assert MaxLatency(200).score(ctx).verdict is Verdict.PASS
    assert MaxLatency(100).score(ctx).verdict is Verdict.FAIL
    assert MaxCost(0.01).score(ctx).verdict is Verdict.PASS
    assert MaxTokens(40).score(ctx).verdict is Verdict.FAIL


def test_usage_missing_is_skip() -> None:
    ctx = ScoreContext(output=ModelOutput.from_text("ok"))  # no usage reported
    assert MaxLatency(100).score(ctx).verdict is Verdict.SKIP
    assert MaxCost(0.01).score(ctx).verdict is Verdict.SKIP


def test_trajectory_assertions() -> None:
    transcript = (
        Step("assistant", tool_calls=(ToolCall("search"),)),
        Step("assistant", tool_calls=(ToolCall("summarize"),)),
    )
    ctx = ScoreContext(output=ModelOutput(transcript=transcript))
    assert StepCount(2).score(ctx).verdict is Verdict.PASS
    assert StepCount(1).score(ctx).verdict is Verdict.FAIL
    assert ToolSequence("search", "summarize").score(ctx).verdict is Verdict.PASS
    assert ToolSequence("summarize", "search").score(ctx).verdict is Verdict.FAIL  # order matters
    assert NoErrors().score(ctx).verdict is Verdict.PASS


def test_tool_called_present_absent_and_must_not_call() -> None:
    called = ScoreContext(output=ModelOutput(tool_calls=(ToolCall("search"),)))
    absent = ScoreContext(output=ModelOutput())  # no tools at all
    # plain "was it called"
    assert ToolCalled("search").score(called).verdict is Verdict.PASS
    assert ToolCalled("search").score(absent).verdict is Verdict.FAIL
    # "must NOT be called" via Not(ToolCalled(...))
    assert Not(ToolCalled("search")).score(absent).verdict is Verdict.PASS
    assert Not(ToolCalled("search")).score(called).verdict is Verdict.FAIL


def test_tool_called_sees_mid_trajectory_calls() -> None:
    # a tool used during the trajectory counts, even if absent from final tool_calls
    out = ModelOutput(transcript=(Step("assistant", tool_calls=(ToolCall("search"),)),))
    assert ToolCalled("search").score(ScoreContext(output=out)).verdict is Verdict.PASS
    assert Not(ToolCalled("delete")).score(ScoreContext(output=out)).verdict is Verdict.PASS


def test_no_errors_fails_on_errored_step() -> None:
    ctx = ScoreContext(output=ModelOutput(transcript=(Step("tool", error="boom"),)))
    assert NoErrors().score(ctx).verdict is Verdict.FAIL


def test_missing_transcript_is_skip_not_pass() -> None:
    ctx = ScoreContext(output=ModelOutput.from_text("ok"))  # no transcript reported
    assert StepCount(5).score(ctx).verdict is Verdict.SKIP
    assert NoErrors().score(ctx).verdict is Verdict.SKIP
    # an explicitly empty transcript IS evidence (reported, zero steps)
    empty = ScoreContext(output=ModelOutput(transcript=()))
    assert StepCount(5).score(empty).verdict is Verdict.PASS
    assert NoErrors().score(empty).verdict is Verdict.PASS


def test_evidence_assertion_identity_avoids_floats() -> None:
    # float thresholds are str-encoded in identity (canonical rejects floats)
    assert MaxCost(0.01).identity == {"max_cost": "0.01"}
    spec = EvalSpec("cost", Target(all_of=("t",)), MaxCost(0.01))  # must not raise
    assert isinstance(eval_spec_hash(spec), str)


# --- pairwise ---------------------------------------------------------------


class PreferLonger:
    @property
    def identity(self) -> object:
        return {"prefer_longer": 1}

    def compare(self, candidate: ModelOutput, baseline: ModelOutput) -> Score:
        better = len(candidate.text) > len(baseline.text)
        return Score("prefer_longer", Verdict.PASS if better else Verdict.FAIL)


def greet_unit() -> p.Unit:
    return p.Unit("U", params=("name",), sections=(p.Static("body", "{{name}}", tags=("t",)),))


def test_pairwise_compares_by_key() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("x"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    candidate = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("longer answer")))
    baseline = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("hi")))
    compared = pairwise(candidate, baseline, PreferLonger(), baseline_id="baseline-model")
    assert len(compared) == 1
    assert compared[0].score.verdict is Verdict.PASS  # candidate is longer
    # the pairwise result has a distinct identity + the comparison metric
    assert compared[0].metric == "prefer_longer"
    assert compared[0].eval_spec_hash != candidate[0].eval_spec_hash


def test_pairwise_identity_distinguishes_baselines() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("x"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    cand = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("hello")))
    base1 = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("hi")))
    base2 = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("yo")))
    r1 = pairwise(cand, base1, PreferLonger(), baseline_id="b1")[0]
    r2 = pairwise(cand, base2, PreferLonger(), baseline_id="b2")[0]
    # same candidate + scorer, different baseline → distinct result identity
    assert r1.eval_spec_hash != r2.eval_spec_hash


def test_pairwise_requires_baseline_id() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("x"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    cand = run(greet_unit(), pl, SimulatedModel.fixed(ModelOutput.from_text("a")))
    with pytest.raises(ValueError, match="baseline_id"):
        pairwise(cand, cand, PreferLonger(), baseline_id="")


# --- caching ----------------------------------------------------------------


class CountingModel:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, messages: object) -> ModelOutput:
        self.calls += 1
        return ModelOutput.from_text("answer")


def test_cache_avoids_repeat_model_calls() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("answer"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    model = CountingModel()
    cache = InMemoryCache()
    # 3 repeats of the same (prompt, prelude) → 1 model call, 3 results
    results = run(greet_unit(), pl, model, repeats=3, cache=cache, cache_namespace="m1@t0")
    assert len(results) == 3
    assert model.calls == 1
    assert all(r.score.verdict is Verdict.PASS for r in results)


def test_cache_requires_namespace() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("answer"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    with pytest.raises(ValueError, match="cache_namespace"):
        run(greet_unit(), pl, CountingModel(), cache=InMemoryCache())  # no namespace


def test_cache_namespace_isolates_models() -> None:
    spec = EvalSpec("m", Target(all_of=("t",)), Contains("answer"))
    pl = plan(greet_unit(), [spec], domains={"name": ["x"]})
    cache = InMemoryCache()
    a, b = CountingModel(), CountingModel()
    run(greet_unit(), pl, a, cache=cache, cache_namespace="model-a")
    run(greet_unit(), pl, b, cache=cache, cache_namespace="model-b")  # different model → no reuse
    assert a.calls == 1
    assert b.calls == 1  # would be 0 if the namespaces collided
