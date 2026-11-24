"""Repetition, aggregation, and the result store — 2b-2, pure (no model)."""

from __future__ import annotations

import pytest

import peisinoe_core as p
from peisinoe_tools.evals import (
    Contains,
    Equals,
    EvalSpec,
    InMemoryResultStore,
    ModelOutput,
    Row,
    Score,
    ScoreContext,
    SimulatedModel,
    Target,
    Verdict,
    aggregate,
    from_records,
    plan,
    run,
    run_dataset,
)


def two_variant_unit() -> p.Unit:
    return p.Unit(
        "U",
        params=("tier", "name"),
        sections=(
            p.Static("intro", "Hi {{name}}.", tags=("smoke",)),
            p.Select(
                "rules",
                on="tier",
                cases={"free": p.Static("f", "brief"), "pro": p.Static("pp", "detailed")},
                default="free",
            ),
        ),
    )


SMOKE = EvalSpec("smoke", Target(all_of=("smoke",)), Contains("Hi"))  # targets both variants


def exact_unit() -> p.Unit:
    return p.Unit("U", params=("name",), sections=(p.Static("body", "Q {{name}}", tags=("t",)),))


# --- repetition -------------------------------------------------------------


def test_repeats_in_run_dataset() -> None:
    pl = plan(two_variant_unit(), [SMOKE])  # 2 tasks
    rows = from_records([{"name": "Ada"}])  # partial → crosses both variants
    dr = run_dataset(two_variant_unit(), pl, rows, SimulatedModel.echo(), repeats=3)
    assert len(dr.results) == 6  # 2 variants x 1 row x 3 repeats
    assert sorted({r.repeat_index for r in dr.results}) == [0, 1, 2]


def test_repeats_in_run() -> None:
    pl = plan(two_variant_unit(), [SMOKE])
    results = run(two_variant_unit(), pl, SimulatedModel.echo(), repeats=2)
    assert len(results) == 4  # 2 tasks x 2 repeats
    assert sorted({r.repeat_index for r in results}) == [0, 1]


def test_repeats_must_be_positive() -> None:
    pl = plan(two_variant_unit(), [SMOKE])
    with pytest.raises(ValueError, match="repeats must be >= 1"):
        run(two_variant_unit(), pl, SimulatedModel.echo(), repeats=0)
    with pytest.raises(ValueError, match="repeats must be >= 1"):
        run_dataset(two_variant_unit(), pl, [], SimulatedModel.echo(), repeats=0)


def test_duplicate_row_ids_rejected() -> None:
    pl = plan(two_variant_unit(), [SMOKE])
    rows = [Row(id="dup", inputs={"name": "A"}), Row(id="dup", inputs={"name": "B"})]
    with pytest.raises(ValueError, match="duplicate row id"):
        run_dataset(two_variant_unit(), pl, rows, SimulatedModel.echo())


# --- aggregation ------------------------------------------------------------


def test_aggregate_by_metric() -> None:
    spec = EvalSpec("exact", Target(all_of=("t",)), Equals())
    pl = plan(exact_unit(), [spec], domains={"name": ["x"]})
    rows = from_records(
        [
            {"name": "a", "expected": "yes"},
            {"name": "b", "expected": "yes"},
            {"name": "c", "expected": "no"},
        ]
    )
    dr = run_dataset(exact_unit(), pl, rows, SimulatedModel.fixed(ModelOutput.from_text("yes")))
    aggs = aggregate(dr.results)
    assert len(aggs) == 1
    agg = aggs[0]
    assert agg.key == "exact"
    assert agg.n == 3
    assert agg.counts == {"pass": 2, "fail": 1}
    assert agg.pass_rate == 2 / 3


def test_equals_needs_an_output_that_is_only_text() -> None:
    def score(*content: p.Part, expected: object = "yes") -> Score:
        return Equals().score(ScoreContext(ModelOutput(content=content), expected=expected))

    image = p.Blob("image/png", b"x")
    assert score(p.Text("yes")).verdict is Verdict.PASS
    assert score(p.Text("y"), p.Text("es")).verdict is Verdict.PASS
    assert score(p.Text("no")).verdict is Verdict.FAIL
    assert score(expected="").verdict is Verdict.PASS  # nothing was said
    mixed: list[tuple[p.Part, ...]] = [
        (p.Text("yes"), image),
        (image, p.Text("yes")),
        (p.Text("yes"), p.Deferred(p.Ref("i/p", "u"))),
    ]
    for content in mixed:
        got = score(*content)
        assert got.verdict is Verdict.FAIL
        assert got.detail == {"reason": "the output is not only text"}
    assert score(image, expected="").verdict is Verdict.FAIL
    assert score(image, expected=None).verdict is Verdict.SKIP
    # text scorers that look for a part still see the text
    said = ModelOutput(content=(p.Text("yes"), image))
    assert Contains("yes").score(ScoreContext(said)).verdict is Verdict.PASS


def test_aggregate_by_custom_key() -> None:
    pl = plan(two_variant_unit(), [SMOKE])
    rows = from_records([{"name": "Ada"}])  # crosses both variants
    dr = run_dataset(two_variant_unit(), pl, rows, SimulatedModel.echo())
    aggs = aggregate(dr.results, by=lambda r: (r.metric, r.structure_hash))
    assert len(aggs) == 2  # one group per variant
    assert all(a.n == 1 and a.pass_rate == 1.0 for a in aggs)


# --- result store -----------------------------------------------------------


def test_in_memory_result_store() -> None:
    spec = EvalSpec("exact", Target(all_of=("t",)), Equals())
    pl = plan(exact_unit(), [spec], domains={"name": ["x"]})
    rows = from_records([{"name": "a", "expected": "yes"}, {"name": "b", "expected": "no"}])
    dr = run_dataset(exact_unit(), pl, rows, SimulatedModel.fixed(ModelOutput.from_text("yes")))

    store = InMemoryResultStore()
    store.extend(dr.results)
    assert len(store.all()) == len(dr.results) == 2
    assert all(r.metric == "exact" for r in store.get(metric="exact"))
    assert len(store.get(row_id="0")) == 1
    assert store.get(metric="missing") == []


def test_store_filters_by_full_key_including_repeat() -> None:
    spec = EvalSpec("exact", Target(all_of=("t",)), Equals())
    pl = plan(exact_unit(), [spec], domains={"name": ["x"]})
    rows = from_records([{"name": "a", "expected": "yes"}])
    dr = run_dataset(
        exact_unit(), pl, rows, SimulatedModel.fixed(ModelOutput.from_text("yes")), repeats=3
    )
    store = InMemoryResultStore()
    store.extend(dr.results)
    assert len(store.get(row_id="0")) == 3
    assert len(store.get(row_id="0", repeat_index=1)) == 1  # the full key is queryable
