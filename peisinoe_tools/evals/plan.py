"""Planning — turn a template + specs into a targeted, identified plan.

:func:`plan` enumerates the reachable configs (under the declared domains),
validates each target (unknown tags → did-you-mean; 0 matches → unreachable),
emits one :class:`EvalTask` per (matched config, spec), and fingerprints the
whole plan. Pure: no model, no execution, deterministic output order.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from peisinoe_core import Assembly, Diagnostic, ReachableConfig, Unit, Value

from ._walk import collect_all_tags
from .diagnostics import unknown_tag_warning, unreachable_target_warning
from .identity import canon_base, canon_domains, eval_spec_hash, plan_fingerprint
from .spec import EvalSpec, Exclude

Template = Unit | Assembly


@dataclass(frozen=True)
class EvalTask:
    """One unit of eval work — a matched config paired with the spec that targets it."""

    config: ReachableConfig
    spec: EvalSpec
    eval_spec_hash: str


@dataclass(frozen=True)
class EvalPlan:
    """The result of planning — targeted tasks, a plan fingerprint, and warnings."""

    tasks: tuple[EvalTask, ...]
    reachable: tuple[ReachableConfig, ...]  # the full space (denominator for coverage/stale)
    plan_fingerprint: str
    warnings: tuple[Diagnostic, ...]


def plan(
    template: Template,
    specs: Sequence[EvalSpec],
    *,
    domains: Mapping[str, Sequence[Value]] | None = None,
    base: Mapping[str, Value] | None = None,
    auto_selects: bool = True,
    exclude: Exclude | None = None,
) -> EvalPlan:
    """Plan the evals over a template's reachable configs.

    ``domains`` / ``base`` / ``auto_selects`` are forwarded to the core's
    ``enumerate_reachable`` (and folded into the fingerprint). ``exclude`` drops
    declared-invalid configs from the *whole* usable space (tasks, ``reachable``,
    and the fingerprint, via its ``key``). ``plan`` may raise via
    ``full_version()`` if any ``Ref`` lacks a fingerprint, even when the domains
    avoid that branch (it hashes the whole template).
    """
    configs = template.enumerate_reachable(domains, base=base, auto_selects=auto_selects)
    if exclude is not None:
        configs = [c for c in configs if not exclude.predicate(c)]
    all_tags = collect_all_tags(template)
    warnings: list[Diagnostic] = []
    tasks: list[EvalTask] = []
    for spec in specs:
        for tag in (*spec.target.all_of, *spec.target.any_of, *spec.target.none_of):
            if tag not in all_tags:
                warnings.append(unknown_tag_warning(tag, all_tags))
        matched = [c for c in configs if spec.target.matches(c.tags, c.structure_hash)]
        if not matched:
            warnings.append(unreachable_target_warning(spec.metric))
        sha = eval_spec_hash(spec)
        tasks.extend(EvalTask(c, spec, sha) for c in matched)
    tasks.sort(key=lambda t: (t.eval_spec_hash, t.config.structure_hash))  # deterministic output
    reachable: list[dict[str, object]] = [
        {"structure_hash": c.structure_hash, "tags": sorted(c.tags)} for c in configs
    ]
    reachable.sort(key=lambda r: str(r["structure_hash"]))
    env: dict[str, object] = {
        "domains": canon_domains(domains),
        "base": canon_base(base),
        "auto_selects": 1 if auto_selects else 0,  # bool → int (canonical rejects bool)
        "exclude": exclude.key if exclude is not None else None,  # rule identity, not result
    }
    fingerprint = plan_fingerprint(template.full_version(), reachable, specs, env)
    return EvalPlan(tuple(tasks), tuple(configs), fingerprint, tuple(warnings))
