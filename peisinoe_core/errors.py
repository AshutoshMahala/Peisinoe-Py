"""Exception hierarchy for the Peisinoe core.

Each concrete error declares its WDP code from closed enum sets — a
:class:`~peisinoe_core.wdp.Severity` (defaulting to ``ERROR``), a
:class:`Component`, a :class:`Primary`, and a
:class:`~peisinoe_core.wdp.Sequence` (or a plain ``int`` for a
project-specific 031-897 code) — never as a hand-typed string. The base
:class:`PeisinoeError` composes the full code, applies the package
namespace centrally, and prepends ``[namespace:S.C.P.NNN]`` plus the
section path (when present) to the message. Each class also carries a
default summary, so even a bare ``raise`` produces a meaningful message.

Codes are assembled at *import time*: a malformed combination raises
``ValueError`` immediately, surfacing mistakes before any error is raised.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import ClassVar

from .wdp import NAMESPACE, Diagnostic, Sequence, Severity, WDPCode


def name_hint(name: str, candidates: Iterable[str]) -> tuple[str, dict[str, object]]:
    """A ``"; did you mean …?"`` suffix + structured fields for a misspelled name.

    Uses stdlib ``difflib`` (no dependency). The suffix is a human hint and is
    **not** part of the conformance surface; the fields carry the candidate set
    and suggestions for machine consumers / other-language ports (which may use
    a different matcher).
    """
    cands = sorted(set(candidates))
    matches = difflib.get_close_matches(name, cands, n=3, cutoff=0.6)
    if not matches:
        suffix = ""
    elif len(matches) == 1:
        suffix = f"; did you mean {matches[0]!r}?"
    else:
        suffix = "; did you mean one of " + ", ".join(repr(m) for m in matches) + "?"
    return suffix, {"candidates": cands, "suggestions": matches}


class Component(StrEnum):
    """WDP Part 2 — Peisinoe's subsystems (project-specific)."""

    BUILD = "Build"
    RESOLVE = "Resolve"
    HASH = "Hash"
    MATERIALIZE = "Materialize"
    SERIALIZE = "Serialize"


class Primary(StrEnum):
    """WDP Part 3 — failure domains within Peisinoe's components."""

    SECTION = "Section"
    PLACEHOLDER = "Placeholder"
    BIND = "Bind"
    DEFAULT = "Default"
    UNIT = "Unit"
    INPUT = "Input"
    SELECT = "Select"
    CONTENT = "Content"
    FINGERPRINT = "Fingerprint"
    KIND = "Kind"
    DATA = "Data"
    MARKER = "Marker"
    SPAN = "Span"
    STAND_IN = "StandIn"


# Project-specific sequence (031-897 range has no reserved names in WDP §6).
# 031 is the first project-specific number; we use it for cycle detection,
# since the reserved 001-030 set has no CYCLE semantic.
CYCLE = 31
# 032 — an aggregate of several input problems found in one validation pass.
MULTIPLE = 32


class PeisinoeError(Exception):
    """Base for every Peisinoe exception.

    An error is the raisable, blocking-severity subset of a WDP
    :class:`~peisinoe_core.wdp.Diagnostic`; each instance embeds one as
    :attr:`diagnostic`. Subclasses set :attr:`component`, :attr:`primary`,
    and :attr:`sequence` (severity defaults to ``ERROR``). Instances accept
    an optional ``section_path`` and optional structured ``fields``.
    """

    severity: ClassVar[Severity] = Severity.ERROR
    component: ClassVar[Component | None] = None
    primary: ClassVar[Primary | None] = None
    sequence: ClassVar[Sequence | int | None] = None
    code: ClassVar[WDPCode | None] = None
    _summary: ClassVar[str] = ""

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        # A class is "concrete" once all three parts resolve (via the MRO).
        # Concrete classes get a validated code; abstract groupings do not.
        if cls.component is not None and cls.primary is not None and cls.sequence is not None:
            cls.code = WDPCode.of(cls.severity, cls.component, cls.primary, cls.sequence)

    def __init__(
        self,
        message: str = "",
        *,
        section_path: str | None = None,
        fields: Mapping[str, object] | None = None,
    ) -> None:
        self.section_path = section_path
        self.raw_message = message
        body = message or self._summary
        if self.code is not None:
            self.diagnostic: Diagnostic | None = Diagnostic(
                self.code, body, section_path, dict(fields or {})
            )
            super().__init__(str(self.diagnostic))
        else:
            # Abstract grouping raised directly (no code); format defensively.
            self.diagnostic = None
            loc = f"at {section_path}: " if section_path else ""
            super().__init__(f"[{NAMESPACE}] {loc}{body}")


# --- Build: Unit/Assembly construction --------------------------------------


class BuildError(PeisinoeError):
    """A Unit/Assembly failed its construction-time validation."""

    component = Component.BUILD


class DuplicateSection(BuildError):
    primary = Primary.SECTION
    sequence = Sequence.DUPLICATE
    _summary = "two sections in a unit share a name"


class DuplicateParam(BuildError):
    primary = Primary.INPUT
    sequence = Sequence.DUPLICATE
    _summary = "two params in a unit share a name"


class UndeclaredPlaceholder(BuildError):
    primary = Primary.PLACEHOLDER
    sequence = Sequence.NOT_FOUND
    _summary = "a placeholder, Input, or Select references an undeclared param"


class UnboundChildParam(BuildError):
    primary = Primary.BIND
    sequence = Sequence.MISSING
    _summary = "a bind does not cover (or over-covers) the unit's params"


class UnknownCaseDefault(BuildError):
    primary = Primary.DEFAULT
    sequence = Sequence.NOT_FOUND
    _summary = "a Select default names a case that does not exist"


class InvalidMarker(BuildError):
    primary = Primary.MARKER
    sequence = Sequence.INVALID
    _summary = "markers must map str -> str|int|bool"


class CircularUnit(BuildError):
    primary = Primary.UNIT
    sequence = CYCLE
    _summary = "a unit transitively contains itself"


class BuildValidationError(BuildError):
    """Several construction problems found in one pass (undeclared names, dup sections).

    The build-time twin of :class:`InputValidationError`: a single problem is
    raised as its specific type; sub-errors are in :attr:`problems`.
    """

    primary = Primary.SECTION
    sequence = MULTIPLE
    _summary = "several build-time problems were found in one pass"

    def __init__(self, problems: list[PeisinoeError], *, section_path: str | None = None) -> None:
        self.problems: tuple[PeisinoeError, ...] = tuple(problems)
        listed = "\n".join(f"  - {pr}" for pr in self.problems)
        super().__init__(
            f"{len(self.problems)} build problem(s):\n{listed}", section_path=section_path
        )


# --- Resolve: applying inputs ----------------------------------------------


class ResolveError(PeisinoeError):
    """Resolution against a set of inputs failed."""

    component = Component.RESOLVE


class MissingInput(ResolveError):
    primary = Primary.INPUT
    sequence = Sequence.MISSING
    _summary = "a required param was not provided"


class UnknownInput(ResolveError):
    primary = Primary.INPUT
    sequence = Sequence.INVALID
    _summary = "an input is not a declared param of this template"


class InvalidInputType(ResolveError):
    primary = Primary.INPUT
    sequence = Sequence.MISMATCH
    _summary = "an input value has an unsupported type"


class InvalidSpan(ResolveError):
    primary = Primary.SPAN
    sequence = Sequence.INVALID
    _summary = "a sensitive span does not fit the value it marks"


class UnselectableInput(ResolveError):
    primary = Primary.SELECT
    sequence = Sequence.MISMATCH
    _summary = "a Select received a non-scalar (binary) branch key"


class PlaceholderTypeError(ResolveError):
    primary = Primary.PLACEHOLDER
    sequence = Sequence.MISMATCH
    _summary = "a binary value was embedded in text via a placeholder"


class NoCaseMatched(ResolveError):
    primary = Primary.SELECT
    sequence = Sequence.NOT_FOUND
    _summary = "no Select case matched and no default was set"


class UnknownArrangeKey(ResolveError):
    primary = Primary.SELECT
    sequence = Sequence.INVALID
    _summary = "an Arrange received a key that is not one of its items"


class PlaceholderUnbound(ResolveError):
    primary = Primary.PLACEHOLDER
    sequence = Sequence.MISSING
    _summary = "a placeholder had no value in scope"


class CircularBinding(ResolveError):
    primary = Primary.BIND
    sequence = CYCLE
    _summary = "bind resolution exceeded the depth cap (cycle)"


class InputValidationError(ResolveError):
    """Several input problems found in one pass (missing / unknown / wrong type).

    Carries the individual errors in :attr:`problems` so a consumer can render
    or branch on each; a *single* problem is raised as its specific type, so
    this fires only when there is genuinely more than one.
    """

    primary = Primary.INPUT
    sequence = MULTIPLE
    _summary = "one or more inputs are missing, unknown, or the wrong type"

    def __init__(self, problems: list[PeisinoeError], *, section_path: str | None = None) -> None:
        self.problems: tuple[PeisinoeError, ...] = tuple(problems)
        listed = "\n".join(f"  - {pr}" for pr in self.problems)
        super().__init__(
            f"{len(self.problems)} input problem(s):\n{listed}", section_path=section_path
        )


# --- Hash ------------------------------------------------------------------


class HashError(PeisinoeError):
    """A content-addressed hash could not be computed."""

    component = Component.HASH


class UnhashableContent(HashError):
    primary = Primary.CONTENT
    sequence = Sequence.MISSING
    _summary = "a Ref has no fingerprint; cannot hash without loading"


# --- Materialize -----------------------------------------------------------


class MaterializeError(PeisinoeError):
    """Materialization (loading/rendering) failed."""

    component = Component.MATERIALIZE


class ContentLoadError(MaterializeError):
    primary = Primary.CONTENT
    sequence = Sequence.UNAVAILABLE
    _summary = "referenced content could not be loaded"


class FingerprintMismatch(MaterializeError):
    primary = Primary.FINGERPRINT
    sequence = Sequence.CORRUPTED
    _summary = "loaded bytes do not match the declared fingerprint"


class NotTextOnly(MaterializeError):
    primary = Primary.CONTENT
    sequence = Sequence.UNSUPPORTED
    _summary = "materialize_text on a prompt that has non-text content"


class NoStandIn(MaterializeError):
    primary = Primary.STAND_IN
    sequence = Sequence.UNSUPPORTED
    _summary = "a sensitive part that is not text has no stand-in"


# --- Serialization ---------------------------------------------------------


class SerializationError(PeisinoeError):
    """A tree could not be (de)serialized."""

    component = Component.SERIALIZE
    primary = Primary.DATA
    sequence = Sequence.INVALID
    _summary = "malformed serialized data"


class UnknownKind(SerializationError):
    primary = Primary.KIND
    sequence = Sequence.UNSUPPORTED
    _summary = "unknown kind or tag in serialized data"
