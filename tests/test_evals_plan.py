"""Eval targeting, identity, and planning — pure, no model.

Covers ``Target`` / ``EvalSpec``, ``plan()``, the content-addressed identities
(``eval_spec_hash`` / ``plan_fingerprint`` / ``run_fingerprint``), and the
target-validity warnings.
"""

from __future__ import annotations

import pytest

import peisinoe_core as p
from peisinoe_tools.evals import (
    EvalRunMeta,
    EvalSpec,
    Target,
    eval_spec_hash,
    plan,
    run_fingerprint,
)
from peisinoe_tools.evals._walk import collect_all_tags
from peisinoe_tools.evals.identity import canon_base, canon_domains

# --- fixtures ---------------------------------------------------------------


def tiered_unit() -> p.Unit:
    """free → (no tags); pro → safety. 'rules' Select tagged on the branch."""
    return p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Static("intro", "Hi.", tags=("smoke",)),
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief", tags=("free-only",)),
                    "pro": p.Static("pp", "detailed", tags=("safety",)),
                },
                default="free",
            ),
        ),
    )


def unit_safety_on(case: str) -> p.Unit:
    """Same structure, same tag set {safety}, but 'safety' lives on ``case``."""
    return p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select(
                "rules",
                on="tier",
                cases={
                    "free": p.Static("f", "brief", tags=("safety",) if case == "free" else ()),
                    "pro": p.Static("pp", "detailed", tags=("safety",) if case == "pro" else ()),
                },
                default="free",
            ),
        ),
    )


SPEC = EvalSpec(metric="m", target=Target(all_of=("safety",)), scorer="s:v1")


# --- 1. Target.matches ------------------------------------------------------


def test_target_matches() -> None:
    assert Target(all_of=("a", "b")).matches(frozenset({"a", "b", "c"}), "h")
    assert not Target(all_of=("a", "z")).matches(frozenset({"a"}), "h")
    assert Target(any_of=("a", "z")).matches(frozenset({"a"}), "h")
    assert not Target(any_of=("y", "z")).matches(frozenset({"a"}), "h")
    assert not Target(none_of=("a",)).matches(frozenset({"a"}), "h")
    assert Target(structure_hash="h").matches(frozenset(), "h")
    assert not Target(structure_hash="h").matches(frozenset(), "other")


# --- 2. pin vs tags forbidden ----------------------------------------------


def test_pin_and_tags_forbidden() -> None:
    with pytest.raises(ValueError, match="pin cannot be combined"):
        Target(structure_hash="h", all_of=("safety",))


# --- 3. plan() selects targeted configs (Unit and Assembly) -----------------


def test_plan_selects_targeted_configs_unit() -> None:
    result = plan(tiered_unit(), [SPEC])
    assert len(result.tasks) == 1
    assert "safety" in result.tasks[0].config.tags
    assert result.tasks[0].config.selections == {"U > rules": "pro"}


def test_plan_selects_targeted_configs_assembly() -> None:
    child = tiered_unit()
    asm = p.Assembly("A", (p.MessageSpec("system", child, {"tier": "{{tier}}"}),))
    assert collect_all_tags(asm) == frozenset({"smoke", "free-only", "safety"})
    result = plan(asm, [SPEC])
    assert len(result.tasks) == 1
    assert "safety" in result.tasks[0].config.tags


# --- 4. validity warnings are coded W diagnostics ---------------------------


def test_unknown_tag_warning_has_did_you_mean() -> None:
    spec = EvalSpec(metric="m", target=Target(all_of=("saftey",)), scorer="s:v1")
    result = plan(tiered_unit(), [spec])
    unknown = [w for w in result.warnings if w.fields.get("tag") == "saftey"]
    assert len(unknown) == 1
    assert unknown[0].severity == "W"
    assert str(unknown[0].code).startswith("peisinoe:W.Plan.Target.")
    assert "did you mean 'safety'?" in unknown[0].message


def test_unreachable_target_warning() -> None:
    # safety ∈ pro, free-only ∈ free — never co-occur → 0 configs.
    spec = EvalSpec(metric="m", target=Target(all_of=("safety", "free-only")), scorer="s:v1")
    result = plan(tiered_unit(), [spec])
    unreachable = [w for w in result.warnings if w.fields.get("metric") == "m"]
    assert len(unreachable) == 1
    assert unreachable[0].severity == "W"
    assert "0 reachable configs" in unreachable[0].message
    assert not result.tasks


# --- 5. eval_spec_hash sensitivity ------------------------------------------


def test_eval_spec_hash_changes_with_each_field() -> None:
    base = EvalSpec("m", Target(all_of=("safety",)), "s:v1", dataset_version="d1")
    same = EvalSpec("m", Target(all_of=("safety",)), "s:v1", dataset_version="d1")
    assert eval_spec_hash(base) == eval_spec_hash(same)
    assert eval_spec_hash(base) != eval_spec_hash(EvalSpec("m2", base.target, "s:v1", "d1"))
    assert eval_spec_hash(base) != eval_spec_hash(
        EvalSpec("m", Target(all_of=("other",)), "s:v1", "d1")
    )
    assert eval_spec_hash(base) != eval_spec_hash(EvalSpec("m", base.target, "s:v2", "d1"))
    assert eval_spec_hash(base) != eval_spec_hash(EvalSpec("m", base.target, "s:v1", "d2"))


def test_eval_spec_hash_accepts_declarative_scorer_data() -> None:
    spec = EvalSpec("m", Target(all_of=("safety",)), {"type": "contains", "value": "sources:"})
    assert isinstance(eval_spec_hash(spec), str)


# --- 6. the dragon: tag movement ---------------------------------------------


def test_plan_fingerprint_detects_tag_movement() -> None:
    on_pro, on_free = unit_safety_on("pro"), unit_safety_on("free")
    # Same full_version, same set of config structure_hashes, same tag set …
    assert on_pro.full_version() == on_free.full_version()
    assert {c.structure_hash for c in on_pro.enumerate_reachable()} == {
        c.structure_hash for c in on_free.enumerate_reachable()
    }
    assert collect_all_tags(on_pro) == collect_all_tags(on_free) == frozenset({"safety"})
    # … yet the plan fingerprint differs, because the tag moved branches.
    assert plan(on_pro, [SPEC]).plan_fingerprint != plan(on_free, [SPEC]).plan_fingerprint


def test_plan_fingerprint_detects_add_remove() -> None:
    with_tag = plan(unit_safety_on("pro"), [SPEC]).plan_fingerprint
    without = p.Unit(
        "U",
        params=("tier",),
        sections=(
            p.Select(
                "rules",
                on="tier",
                cases={"free": p.Static("f", "brief"), "pro": p.Static("pp", "detailed")},
                default="free",
            ),
        ),
    )
    assert plan(without, [SPEC]).plan_fingerprint != with_tag


# --- 7. fingerprint reflects domains / base / auto_selects ------------------


def test_plan_fingerprint_reflects_env() -> None:
    u = tiered_unit()
    fp_auto = plan(u, [SPEC]).plan_fingerprint
    fp_no_auto = plan(u, [SPEC], auto_selects=False).plan_fingerprint
    fp_domains = plan(u, [SPEC], domains={"tier": ["free", "pro"]}).plan_fingerprint
    assert fp_auto != fp_no_auto
    assert fp_auto != fp_domains


# --- 8. deterministic task ordering -----------------------------------------


def test_tasks_sorted_deterministically() -> None:
    specs = [
        EvalSpec("answer", Target(any_of=("safety", "free-only")), "s:v1"),
        EvalSpec("format", Target(all_of=("smoke",)), "s:v1"),
    ]
    keys = [(t.eval_spec_hash, t.config.structure_hash) for t in plan(tiered_unit(), specs).tasks]
    assert keys == sorted(keys)


# --- 9. canonical guard ------------------------------------------------------


@pytest.mark.parametrize("bad", [0.2, True, lambda x: x])
def test_canonical_guard_rejects_non_identity_scorer(bad: object) -> None:
    with pytest.raises(TypeError):
        EvalSpec("m", Target(all_of=("safety",)), bad)


# --- 10. Target normalization -----------------------------------------------


def test_target_normalizes_and_rejects() -> None:
    t = Target(all_of=["b", "a", "a"])  # type: ignore[arg-type]
    assert t.all_of == ("a", "b")
    with pytest.raises(TypeError):
        Target(all_of=(1,))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="contradiction"):
        Target(all_of=("x",), none_of=("x",))
    # order / dupes do not change identity
    a = EvalSpec("m", Target(all_of=("a", "b")), "s:v1")
    b = EvalSpec("m", Target(all_of=["b", "a", "a"]), "s:v1")  # type: ignore[arg-type]
    assert eval_spec_hash(a) == eval_spec_hash(b)


# --- 11. canonical env (Blob / Ref / Arrange-list domains) ------------------


def test_canon_routes_core_values_through_value_canonical() -> None:
    blob = p.Blob("image/png", b"x")
    assert canon_base({"img": blob}) == {"img": {"blob": blob.sha}}
    assert canon_domains({"layout": [("a",), ("a", "b")]}) == {
        "layout": [{"list": [{"s": "a"}]}, {"list": [{"s": "a"}, {"s": "b"}]}]
    }


def test_plan_with_arrange_list_domains() -> None:
    arr = p.Unit(
        "U",
        params=("layout",),
        sections=(
            p.Arrange(
                "body",
                on="layout",
                items={
                    "a": p.Static("a", "[A]", tags=("a-tag",)),
                    "b": p.Static("b", "[B]", tags=("b-tag",)),
                },
            ),
        ),
    )
    result = plan(
        arr,
        [EvalSpec("m", Target(all_of=("a-tag",)), "s:v1")],
        domains={"layout": [("a",), ("a", "b")]},
    )
    assert isinstance(result.plan_fingerprint, str)
    assert result.tasks  # at least one config includes 'a'


# --- 12. run_fingerprint -----------------------------------------------------


def _meta(**over: object) -> EvalRunMeta:
    base: dict[str, object] = dict(
        model_name="gpt",
        model_params={"temperature": "0.2"},
        harness_name="h",
        harness_version="1",
        scorer_name="s",
        scorer_version="1",
        eval_spec_hash="abc",
        dataset_id="d",
        dataset_version="1",
        prompt_full_version="fv",
        started_at="2026-01-01T00:00:00Z",
    )
    base.update(over)
    return EvalRunMeta(**base)  # type: ignore[arg-type]


def test_run_fingerprint_excludes_started_at() -> None:
    assert run_fingerprint(_meta()) == run_fingerprint(_meta(started_at="2099-12-31T00:00:00Z"))


def test_run_fingerprint_changes_on_comparability_fields() -> None:
    base = run_fingerprint(_meta())
    assert base != run_fingerprint(_meta(model_name="claude"))
    assert base != run_fingerprint(_meta(scorer_version="2"))
    assert base != run_fingerprint(_meta(dataset_version="2"))
    assert base != run_fingerprint(_meta(model_params={"temperature": "0.7"}))


def test_run_meta_rejects_float_params() -> None:
    with pytest.raises(TypeError):
        _meta(model_params={"temperature": 0.2})


# --- 13. determinism ---------------------------------------------------------


def test_determinism() -> None:
    a, b = plan(tiered_unit(), [SPEC]), plan(tiered_unit(), [SPEC])
    assert a.plan_fingerprint == b.plan_fingerprint
    assert [t.eval_spec_hash for t in a.tasks] == [t.eval_spec_hash for t in b.tasks]
