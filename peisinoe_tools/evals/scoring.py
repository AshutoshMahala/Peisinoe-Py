"""Scoring — verdicts, the scorer protocol, and declarative assertions.

A :class:`Scorer` carries both an :attr:`~Scorer.identity` (the hashable bit
``eval_spec_hash`` uses) and a :meth:`~Scorer.score` method (the executable) — so
"what was hashed" and "what runs" can never drift. The built-in assertions
(:class:`Contains`, :class:`Regex`, :class:`ToolCalled`, :class:`Validate`) are
declarative scorers whose identity is their own data; :class:`Validate` adapts a
bring-your-own, format-agnostic :class:`Validator`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, runtime_checkable

from peisinoe_core import ReachableConfig, Value

from .runtime import ModelOutput


class Verdict(Enum):
    """The outcome of a score — an enum, never a bare bool."""

    PASS = "pass"
    FAIL = "fail"
    PARTIAL = "partial"
    ERROR = "error"  # the scorer or model failed
    SKIP = "skip"  # not applicable


@dataclass(frozen=True)
class Score:
    """One metric's result — a verdict, an optional numeric value, and detail."""

    metric: str
    verdict: Verdict
    value: float | None = None
    detail: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoreContext:
    """What a scorer sees — the observed output, the row's inputs, and the config."""

    output: ModelOutput
    inputs: Mapping[str, Value] = field(default_factory=dict)
    expected: object = None
    config: ReachableConfig | None = None


@runtime_checkable
class Scorer(Protocol):
    """A scorer: a hashable ``identity`` plus an executable ``score``."""

    @property
    def identity(self) -> object: ...

    def score(self, ctx: ScoreContext) -> Score: ...


@runtime_checkable
class Validator(Protocol):
    """Bring-your-own, format-agnostic validity check over the score context."""

    def __call__(self, ctx: ScoreContext) -> bool: ...


def _verdict(ok: bool) -> Verdict:
    return Verdict.PASS if ok else Verdict.FAIL


@dataclass(frozen=True)
class Contains:
    """Assert the output text contains ``needle``."""

    needle: str
    metric: str = "contains"

    @property
    def identity(self) -> object:
        return {"contains": self.needle}

    def score(self, ctx: ScoreContext) -> Score:
        ok = self.needle in ctx.output.text
        return Score(self.metric, _verdict(ok), detail={"needle": self.needle})


@dataclass(frozen=True)
class Regex:
    """Assert the output text matches ``pattern`` (``re.search``)."""

    pattern: str
    metric: str = "regex"

    @property
    def identity(self) -> object:
        return {"regex": self.pattern}

    def score(self, ctx: ScoreContext) -> Score:
        ok = re.search(self.pattern, ctx.output.text) is not None
        return Score(self.metric, _verdict(ok), detail={"pattern": self.pattern})


@dataclass(frozen=True)
class ToolCalled:
    """Assert the model called a tool named ``name``."""

    name: str
    metric: str = "tool_called"

    @property
    def identity(self) -> object:
        return {"tool_called": self.name}

    def score(self, ctx: ScoreContext) -> Score:
        ok = any(call.name == self.name for call in ctx.output.tool_calls)
        return Score(self.metric, _verdict(ok), detail={"name": self.name})


@dataclass(frozen=True)
class Validate:
    """Adapt a bring-your-own :class:`Validator` into a scorer.

    The validator is opaque code, so identity is the declared ``key`` (bump it
    when behavior changes — the same discipline as an opaque scorer).
    """

    validator: Validator
    key: str
    metric: str = "valid"

    @property
    def identity(self) -> object:
        return {"validate": self.key}

    def score(self, ctx: ScoreContext) -> Score:
        return Score(self.metric, _verdict(self.validator(ctx)), detail={"key": self.key})


@dataclass(frozen=True)
class Equals:
    """Assert the output text equals the row's ``expected`` (a text convenience)."""

    metric: str = "equals"

    @property
    def identity(self) -> object:
        return {"equals": "text"}

    def score(self, ctx: ScoreContext) -> Score:
        if ctx.expected is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no expected"})
        return Score(self.metric, _verdict(ctx.output.text == ctx.expected))


_FLIP = {Verdict.PASS: Verdict.FAIL, Verdict.FAIL: Verdict.PASS}


@dataclass(frozen=True)
class Not:
    """Invert a scorer's verdict (PASS↔FAIL; ERROR/SKIP/PARTIAL pass through)."""

    scorer: Scorer
    metric: str = "not"

    @property
    def identity(self) -> object:
        return {"not": self.scorer.identity}

    def score(self, ctx: ScoreContext) -> Score:
        inner = self.scorer.score(ctx)
        flipped = _FLIP.get(inner.verdict, inner.verdict)
        return Score(self.metric, flipped, detail={"inner": inner.verdict.value})


class AllOf:
    """PASS iff every sub-scorer passes (ERROR if any errored)."""

    def __init__(self, *scorers: Scorer, metric: str = "all") -> None:
        if not scorers:
            raise ValueError("AllOf requires at least one scorer")
        self.scorers = scorers
        self.metric = metric

    @property
    def identity(self) -> object:
        return {"all": [s.identity for s in self.scorers]}

    def score(self, ctx: ScoreContext) -> Score:
        verdicts = [s.score(ctx).verdict for s in self.scorers]
        if Verdict.ERROR in verdicts:
            verdict = Verdict.ERROR
        elif all(v is Verdict.PASS for v in verdicts):
            verdict = Verdict.PASS
        else:
            verdict = Verdict.FAIL
        return Score(self.metric, verdict, detail={"verdicts": [v.value for v in verdicts]})


class AnyOf:
    """PASS iff any sub-scorer passes (else ERROR if any errored, else FAIL)."""

    def __init__(self, *scorers: Scorer, metric: str = "any") -> None:
        if not scorers:
            raise ValueError("AnyOf requires at least one scorer")
        self.scorers = scorers
        self.metric = metric

    @property
    def identity(self) -> object:
        return {"any": [s.identity for s in self.scorers]}

    def score(self, ctx: ScoreContext) -> Score:
        verdicts = [s.score(ctx).verdict for s in self.scorers]
        if any(v is Verdict.PASS for v in verdicts):
            verdict = Verdict.PASS
        elif Verdict.ERROR in verdicts:
            verdict = Verdict.ERROR
        else:
            verdict = Verdict.FAIL
        return Score(self.metric, verdict, detail={"verdicts": [v.value for v in verdicts]})
