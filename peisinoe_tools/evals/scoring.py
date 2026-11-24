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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, runtime_checkable

from peisinoe_core import ReachableConfig, Text, Value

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
    """Assert tool ``name`` was called (anywhere — transcript or final tool calls).

    Combine with :class:`Not` for the "must **not** be called" case:
    ``Not(ToolCalled("delete"))``.
    """

    name: str
    metric: str = "tool_called"

    @property
    def identity(self) -> object:
        return {"tool_called": self.name}

    def score(self, ctx: ScoreContext) -> Score:
        ok = self.name in _tool_names(ctx.output)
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
    """Assert the output is text and equals the row's ``expected``.

    An output with a part that is not text (an image, say) never equals text.
    """

    metric: str = "equals"

    @property
    def identity(self) -> object:
        return {"equals": "text"}

    def score(self, ctx: ScoreContext) -> Score:
        if ctx.expected is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no expected"})
        if not all(isinstance(part, Text) for part in ctx.output.content):
            return Score(
                self.metric, Verdict.FAIL, detail={"reason": "the output is not only text"}
            )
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


# --- evidence assertions (usage + trajectory) -------------------------------
# Numeric thresholds are encoded as str in `identity` (canonical rejects floats).
# Missing evidence (the harness didn't report it) is SKIP, not FAIL.


@dataclass(frozen=True)
class MaxLatency:
    """PASS if the reported latency is within ``ms`` (SKIP if not reported)."""

    ms: float
    metric: str = "max_latency"

    @property
    def identity(self) -> object:
        return {"max_latency_ms": str(self.ms)}

    def score(self, ctx: ScoreContext) -> Score:
        actual = ctx.output.usage.latency_ms
        if actual is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no latency reported"})
        return Score(self.metric, _verdict(actual <= self.ms), detail={"latency_ms": actual})


@dataclass(frozen=True)
class MaxCost:
    """PASS if the reported cost is within ``cost`` (SKIP if not reported)."""

    cost: float
    metric: str = "max_cost"

    @property
    def identity(self) -> object:
        return {"max_cost": str(self.cost)}

    def score(self, ctx: ScoreContext) -> Score:
        actual = ctx.output.usage.cost
        if actual is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no cost reported"})
        return Score(self.metric, _verdict(actual <= self.cost), detail={"cost": actual})


@dataclass(frozen=True)
class MaxTokens:
    """PASS if total tokens are within ``tokens`` (SKIP if not reported)."""

    tokens: int
    metric: str = "max_tokens"

    @property
    def identity(self) -> object:
        return {"max_tokens": self.tokens}

    def score(self, ctx: ScoreContext) -> Score:
        actual = ctx.output.usage.total_tokens
        if actual is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no tokens reported"})
        return Score(self.metric, _verdict(actual <= self.tokens), detail={"total_tokens": actual})


@dataclass(frozen=True)
class StepCount:
    """PASS if the transcript has at most ``max_steps`` steps."""

    max_steps: int
    metric: str = "step_count"

    @property
    def identity(self) -> object:
        return {"step_count_max": self.max_steps}

    def score(self, ctx: ScoreContext) -> Score:
        transcript = ctx.output.transcript
        if transcript is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no transcript reported"})
        n = len(transcript)
        return Score(self.metric, _verdict(n <= self.max_steps), detail={"steps": n})


class ToolSequence:
    """PASS if the named tools were called in this order (as a subsequence)."""

    def __init__(self, *names: str, metric: str = "tool_sequence") -> None:
        self.names = names
        self.metric = metric

    @property
    def identity(self) -> object:
        return {"tool_sequence": list(self.names)}

    def score(self, ctx: ScoreContext) -> Score:
        actual = _tool_names(ctx.output)
        ok = _is_subsequence(self.names, actual)
        return Score(self.metric, _verdict(ok), detail={"calls": actual})


@dataclass(frozen=True)
class NoErrors:
    """PASS if no transcript step reported an error."""

    metric: str = "no_errors"

    @property
    def identity(self) -> object:
        return {"no_errors": 1}

    def score(self, ctx: ScoreContext) -> Score:
        transcript = ctx.output.transcript
        if transcript is None:
            return Score(self.metric, Verdict.SKIP, detail={"reason": "no transcript reported"})
        errors = [step.error for step in transcript if step.error]
        return Score(self.metric, _verdict(not errors), detail={"errors": errors})


def _tool_names(output: ModelOutput) -> list[str]:
    # tool evidence comes from the transcript if reported, else the output's tool calls
    # (both are "reported", so ToolSequence does not SKIP — empty means "no tools called")
    if output.transcript:
        return [call.name for step in output.transcript for call in step.tool_calls]
    return [call.name for call in output.tool_calls]


def _is_subsequence(needles: Sequence[str], haystack: Sequence[str]) -> bool:
    it = iter(haystack)
    return all(needle in it for needle in needles)
