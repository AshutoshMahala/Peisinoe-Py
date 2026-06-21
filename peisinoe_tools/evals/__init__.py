"""Peisinoe evals — targeting, identity, and planning (Tier 1).

A pure, content-addressed layer over :mod:`peisinoe_core`: describe *what* is
tested and *which* variants it targets (:class:`Target` / :class:`EvalSpec`),
plan it over the reachable configs (:func:`plan`), and mint comparable
identities (:func:`eval_spec_hash` / :func:`plan_fingerprint` /
:func:`run_fingerprint`). No model calls — execution is a later tier. See
``architecture/EvalsTier1Plan.md``.
"""

from __future__ import annotations

from .coverage import CoverageReport, coverage
from .identity import (
    EvalRunMeta,
    eval_hash,
    eval_spec_hash,
    plan_fingerprint,
    run_fingerprint,
)
from .plan import EvalPlan, EvalTask, plan
from .run import RunResult, run
from .runtime import Model, ModelOutput, SimulatedModel, Step, ToolCall, Usage
from .scoring import (
    Contains,
    Regex,
    Score,
    ScoreContext,
    Scorer,
    ToolCalled,
    Validate,
    Validator,
    Verdict,
)
from .spec import EvalSpec, Exclude, Target
from .stale import StaleReport, stale

__all__ = [
    "Contains",
    "CoverageReport",
    "EvalPlan",
    "EvalRunMeta",
    "EvalSpec",
    "EvalTask",
    "Exclude",
    "Model",
    "ModelOutput",
    "Regex",
    "RunResult",
    "Score",
    "ScoreContext",
    "Scorer",
    "SimulatedModel",
    "StaleReport",
    "Step",
    "Target",
    "ToolCall",
    "ToolCalled",
    "Usage",
    "Validate",
    "Validator",
    "Verdict",
    "coverage",
    "eval_hash",
    "eval_spec_hash",
    "plan",
    "plan_fingerprint",
    "run",
    "run_fingerprint",
    "stale",
]
