"""Staleness — what a re-run must reconsider when a prior plan is compared.

A plan-vs-plan diff over the reachable variant space:

- ``plan_changed`` — the ``plan_fingerprint`` differs (content *or* targeting,
  including tag movement that core never hashes);
- ``added`` / ``removed`` — variants that appeared / disappeared (by
  ``structure_hash``);
- ``retargeted`` — variants present in both but now targeted by a different set
  of evals (their ``eval_spec_hash`` set changed).
"""

from __future__ import annotations

from dataclasses import dataclass

from .plan import EvalPlan


@dataclass(frozen=True)
class StaleReport:
    """The difference between a prior and a current plan."""

    plan_changed: bool
    added: tuple[str, ...]  # structure_hashes new in current
    removed: tuple[str, ...]  # structure_hashes gone from prior
    unchanged: tuple[str, ...]  # present in both
    retargeted: tuple[str, ...]  # present in both, different eval_spec_hash set


def _specs_by_config(plan: EvalPlan) -> dict[str, frozenset[str]]:
    out: dict[str, set[str]] = {}
    for task in plan.tasks:
        out.setdefault(task.config.structure_hash, set()).add(task.eval_spec_hash)
    return {k: frozenset(v) for k, v in out.items()}


def stale(prior: EvalPlan, current: EvalPlan) -> StaleReport:
    """Diff ``prior`` against ``current`` to see what a re-run must reconsider."""
    prior_h = {c.structure_hash for c in prior.reachable}
    current_h = {c.structure_hash for c in current.reachable}
    both = prior_h & current_h

    prior_specs = _specs_by_config(prior)
    current_specs = _specs_by_config(current)
    empty: frozenset[str] = frozenset()
    retargeted = sorted(
        h for h in both if prior_specs.get(h, empty) != current_specs.get(h, empty)
    )

    return StaleReport(
        plan_changed=prior.plan_fingerprint != current.plan_fingerprint,
        added=tuple(sorted(current_h - prior_h)),
        removed=tuple(sorted(prior_h - current_h)),
        unchanged=tuple(sorted(both)),
        retargeted=tuple(retargeted),
    )
