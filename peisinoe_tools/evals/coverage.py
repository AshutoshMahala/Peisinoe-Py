"""Coverage — what fraction of the variant space the evals exercise.

Two honest, declared-domain-bounded measures over a plan's reachable space:

- **config coverage** — reachable configs targeted by some eval;
- **branch coverage** — Select cases / Arrange *items* exercised by targeted
  configs. Arrange is item-level, not ordering-level (its orderings are
  factorial — never the denominator).

The denominator is always "reachable under the declared domains," never "all
possible behavior." Validity is bring-your-own: the system knows what is
*reachable*, not what is *valid* — pass ``exclude`` to drop combinations you
declare impossible (e.g. a free tier in the EU region) from the denominator.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from peisinoe_core import ReachableConfig

from .plan import EvalPlan


@dataclass(frozen=True)
class CoverageReport:
    """Config- and branch-level coverage over a plan's reachable space."""

    config_total: int
    config_covered: int
    configs_uncovered: tuple[str, ...]  # structure_hashes with no targeting eval
    branch_total: int
    branch_covered: int
    branches_uncovered: tuple[str, ...]  # "path=case" (Select) / "path:item" (Arrange)
    excluded: int  # reachable configs dropped as invalid by ``exclude``

    @property
    def config_ratio(self) -> float:
        return self.config_covered / self.config_total if self.config_total else 1.0

    @property
    def branch_ratio(self) -> float:
        return self.branch_covered / self.branch_total if self.branch_total else 1.0


def _branches(configs: Iterable[ReachableConfig]) -> set[str]:
    """Branch labels reachable across ``configs`` — Select cases and Arrange items."""
    out: set[str] = set()
    for config in configs:
        for path, selection in config.selections.items():
            if isinstance(selection, list):  # Arrange — item-level, not order-level
                out.update(f"{path}:{item}" for item in selection)
            else:  # Select case
                out.add(f"{path}={selection}")
    return out


def coverage(
    plan: EvalPlan,
    *,
    exclude: Callable[[ReachableConfig], bool] | None = None,
) -> CoverageReport:
    """Coverage of ``plan`` over its reachable space (minus ``exclude``d configs)."""
    reachable = [c for c in plan.reachable if not (exclude and exclude(c))]
    excluded = len(plan.reachable) - len(reachable)
    targeted = {t.config.structure_hash for t in plan.tasks}

    covered_configs = [c for c in reachable if c.structure_hash in targeted]
    uncovered_configs = sorted(
        c.structure_hash for c in reachable if c.structure_hash not in targeted
    )
    all_branches = _branches(reachable)
    covered_branches = _branches(covered_configs)

    return CoverageReport(
        config_total=len(reachable),
        config_covered=len(covered_configs),
        configs_uncovered=tuple(uncovered_configs),
        branch_total=len(all_branches),
        branch_covered=len(covered_branches),
        branches_uncovered=tuple(sorted(all_branches - covered_branches)),
        excluded=excluded,
    )
