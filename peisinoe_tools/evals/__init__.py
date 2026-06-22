"""Peisinoe evals — targeting, identity, and planning (Tier 1).

A pure, content-addressed layer over :mod:`peisinoe_core`: describe *what* is
tested and *which* variants it targets (:class:`Target` / :class:`EvalSpec`),
plan it over the reachable configs (:func:`plan`), and mint comparable
identities (:func:`eval_spec_hash` / :func:`plan_fingerprint` /
:func:`run_fingerprint`). No model calls — execution is a later tier. See
``architecture/EvalsTier1Plan.md``.
"""

from __future__ import annotations

from .aggregate import Aggregate, aggregate
from .cache import Cache, InMemoryCache, cache_key
from .coverage import CoverageReport, coverage
from .dataset import Row, from_records
from .identity import (
    EvalRunMeta,
    eval_hash,
    eval_spec_hash,
    plan_fingerprint,
    run_fingerprint,
)
from .pairwise import PairwiseScorer, pairwise
from .plan import EvalPlan, EvalTask, plan
from .run import Cross, DatasetRun, RunResult, Unmatched, run, run_dataset
from .runtime import Model, ModelOutput, SimulatedModel, Step, ToolCall, Usage
from .scoring import (
    AllOf,
    AnyOf,
    Contains,
    Equals,
    MaxCost,
    MaxLatency,
    MaxTokens,
    NoErrors,
    Not,
    Regex,
    Score,
    ScoreContext,
    Scorer,
    StepCount,
    ToolCalled,
    ToolSequence,
    Validate,
    Validator,
    Verdict,
)
from .spec import EvalSpec, Exclude, Target
from .stale import StaleReport, stale
from .store import InMemoryResultStore, ResultStore

__all__ = [
    "Aggregate",
    "AllOf",
    "AnyOf",
    "Cache",
    "Contains",
    "CoverageReport",
    "Cross",
    "DatasetRun",
    "Equals",
    "EvalPlan",
    "EvalRunMeta",
    "EvalSpec",
    "EvalTask",
    "Exclude",
    "InMemoryCache",
    "InMemoryResultStore",
    "MaxCost",
    "MaxLatency",
    "MaxTokens",
    "Model",
    "ModelOutput",
    "NoErrors",
    "Not",
    "PairwiseScorer",
    "Regex",
    "ResultStore",
    "Row",
    "RunResult",
    "Score",
    "ScoreContext",
    "Scorer",
    "SimulatedModel",
    "StaleReport",
    "Step",
    "StepCount",
    "Target",
    "ToolCall",
    "ToolCalled",
    "ToolSequence",
    "Unmatched",
    "Usage",
    "Validate",
    "Validator",
    "Verdict",
    "aggregate",
    "cache_key",
    "coverage",
    "eval_hash",
    "eval_spec_hash",
    "from_records",
    "pairwise",
    "plan",
    "plan_fingerprint",
    "run",
    "run_dataset",
    "run_fingerprint",
    "stale",
]
