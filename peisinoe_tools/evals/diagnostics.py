"""Eval-layer diagnostics — WDP ``W``-severity warnings on the shared machinery.

These reuse the core's :class:`WDPCode` / :class:`Severity` / :class:`Diagnostic`
(the generic diagnostic foundation), adding the eval layer's own component
(``Plan``) and codes. They are *returned* (in :class:`~peisinoe_tools.evals.plan.EvalPlan`),
never raised — warnings, not errors.
"""

from __future__ import annotations

from collections.abc import Iterable

from peisinoe_core import Diagnostic, Sequence, Severity, WDPCode

from ._walk import suggest

_COMPONENT = "Plan"
_PRIMARY = "Target"


def unknown_tag_warning(tag: str, known: Iterable[str]) -> Diagnostic:
    """``W.Plan.Target`` — a target tag used by no block (with did-you-mean)."""
    code = WDPCode.of(Severity.WARNING, _COMPONENT, _PRIMARY, Sequence.INVALID)
    return Diagnostic(
        code=code,
        message=f"target tag {tag!r} is used by no block{suggest(tag, known)}",
        fields={"tag": tag},
    )


def unreachable_target_warning(metric: str) -> Diagnostic:
    """``W.Plan.Target`` — a target that matches 0 reachable configs."""
    code = WDPCode.of(Severity.WARNING, _COMPONENT, _PRIMARY, Sequence.UNREACHABLE)
    return Diagnostic(
        code=code,
        message=(
            f"target for metric {metric!r} matches 0 reachable configs "
            f"under the declared domains"
        ),
        fields={"metric": metric},
    )
