"""WDP (Waddling Diagnostic Protocol) — Level 0 conformance + namespace.

Implements parts 1-4 (Severity, Component, Primary, Sequence) of the
WDP specification plus the namespace prefix from part 7. No compact
IDs (part 5) and no catalog system (parts 8-9) — those are higher
conformance levels we do not need.

Display form:

    <namespace>:<SEVERITY>.<COMPONENT>.<PRIMARY>.<SEQUENCE>
    peisinoe:E.Build.Section.001

Exception classes declare their code from the closed enum sets below
(:class:`Severity`, :class:`Sequence`) plus project-specific
``Component``/``Primary`` values — never as a hand-typed string. The base
``PeisinoeError`` composes the full code (with the namespace applied
*centrally*, once, from :data:`NAMESPACE`) and prepends it to the message.

Spec references:
- STRUCTURE.md §3: 5-part structure
- 1-SEVERITY.md §4: severity set (closed) — regex ^[EWCBSHKIT]$
- 2-COMPONENT.md §3.2: component regex ^[A-Z][a-zA-Z0-9]{0,15}$
- 3-PRIMARY.md §3.3: primary regex ^[A-Z][a-zA-Z0-9]{0,15}$
- 4-SEQUENCE.md §9.1: numeric regex ^[0-9]{3}$, range 001-999, 000 reserved
- 6-SEQUENCE-CONVENTIONS.md §4/§6: reserved sequence semantics (001-030, 998-999)
- 7-NAMESPACES.md §3.1/§8.2: namespace is a prefix; regex ^[a-z][a-z0-9_]{0,31}$
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum

# This package's namespace per WDP §7.3 — matches the repo / package name.
NAMESPACE: str = "peisinoe"


class Severity(StrEnum):
    """WDP Part 1 — the closed severity set (1-SEVERITY.md §4)."""

    ERROR = "E"
    WARNING = "W"
    CRITICAL = "C"
    BLOCKED = "B"
    SUCCESS = "S"
    COMPLETED = "K"
    INFO = "I"
    TRACE = "T"
    HELP = "H"


class Sequence(IntEnum):
    """WDP Part 6 — reserved sequence semantics (6-SEQUENCE-CONVENTIONS.md).

    Numbers 031-897 are project-specific and have no names here; pass a
    plain ``int`` for those. ``WDPCode.of`` formats any value as ``NNN``.
    """

    # Input / data validation (001-010)
    MISSING = 1
    MISMATCH = 2
    INVALID = 3
    OVERFLOW = 4
    UNDERFLOW = 5
    OUT_OF_BOUNDS = 6
    DUPLICATE = 7
    DENIED = 8
    UNSUPPORTED = 9
    DEPRECATED = 10
    # State / lifecycle (011-020)
    UNINITIALIZED = 11
    ALREADY_INIT = 12
    CLOSED = 13
    CANCELLED = 14
    IN_PROGRESS = 15
    NOT_READY = 16
    TIMEOUT = 17
    STALE = 18
    # Resource / storage (021-030)
    NOT_FOUND = 21
    ALREADY_EXISTS = 22
    CONFLICT = 23
    LOCKED = 24
    CORRUPTED = 25
    EXHAUSTED = 26
    UNAVAILABLE = 27
    UNREACHABLE = 28
    DISCONNECTED = 29
    # Success / completion (998-999)
    PARTIAL = 998
    COMPLETE = 999

# Regex patterns from the spec. Anchored and exact.
_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_SEVERITY_RE = re.compile(r"^[EWCBSHKIT]$")
_COMPONENT_RE = re.compile(r"^[A-Z][a-zA-Z0-9]{0,15}$")
_PRIMARY_RE = re.compile(r"^[A-Z][a-zA-Z0-9]{0,15}$")
_SEQUENCE_RE = re.compile(r"^[0-9]{3}$")

# Combined form: namespace:SEVERITY.COMPONENT.PRIMARY.SEQUENCE
_FULL_RE = re.compile(
    r"^([a-z][a-z0-9_]{0,31}):"
    r"([EWCBSHKIT])\."
    r"([A-Z][a-zA-Z0-9]{0,15})\."
    r"([A-Z][a-zA-Z0-9]{0,15})\."
    r"([0-9]{3})$"
)

# Severity priorities per 1-SEVERITY.md §4.2.
_SEVERITY_PRIORITY: dict[str, int] = {
    "E": 8,  # Error
    "B": 7,  # Blocked
    "C": 6,  # Critical
    "W": 5,  # Warning
    "H": 4,  # Help
    "S": 3,  # Success
    "K": 2,  # Completed
    "I": 1,  # Info
    "T": 0,  # Trace
}

# Tone classification per 1-SEVERITY.md §6.
_SEVERITY_TONE: dict[str, str] = {
    "E": "negative",
    "B": "negative",
    "C": "negative",
    "W": "negative",
    "H": "neutral",
    "S": "positive",
    "K": "positive",
    "I": "neutral",
    "T": "neutral",
}

# Severities that block further execution per 1-SEVERITY.md §5.
_BLOCKING_SEVERITIES: frozenset[str] = frozenset({"E", "B"})


@dataclass(frozen=True)
class WDPCode:
    """A parsed WDP diagnostic code with optional namespace.

    The dataclass is the canonical in-memory representation; ``str()``
    returns the display form (``peisinoe:E.Build.Section.001``).
    """

    severity: str
    component: str
    primary: str
    sequence: str
    namespace: str = NAMESPACE

    def __post_init__(self) -> None:
        # Validate every field against its spec regex. Raises ValueError
        # with a message naming the offending field — useful when
        # adding new error classes.
        if not _NAMESPACE_RE.match(self.namespace):
            raise ValueError(
                f"invalid WDP namespace {self.namespace!r}: "
                f"expected match for {_NAMESPACE_RE.pattern!r}"
            )
        if not _SEVERITY_RE.match(self.severity):
            raise ValueError(
                f"invalid WDP severity {self.severity!r}: "
                f"expected one of E,W,C,B,S,K,I,T,H"
            )
        if not _COMPONENT_RE.match(self.component):
            raise ValueError(
                f"invalid WDP component {self.component!r}: "
                f"expected match for {_COMPONENT_RE.pattern!r}"
            )
        if not _PRIMARY_RE.match(self.primary):
            raise ValueError(
                f"invalid WDP primary {self.primary!r}: "
                f"expected match for {_PRIMARY_RE.pattern!r}"
            )
        if not _SEQUENCE_RE.match(self.sequence):
            raise ValueError(
                f"invalid WDP sequence {self.sequence!r}: expected three digits"
            )
        if self.sequence == "000":
            raise ValueError("WDP sequence '000' is reserved (4-SEQUENCE §4.5)")

    def __str__(self) -> str:
        # WDP §3.1/§5.1: namespace is a PREFIX to the structured code.
        return (
            f"{self.namespace}:{self.severity}.{self.component}."
            f"{self.primary}.{self.sequence}"
        )

    @classmethod
    def of(
        cls,
        severity: Severity | str,
        component: str,
        primary: str,
        sequence: Sequence | int | str,
        namespace: str = NAMESPACE,
    ) -> WDPCode:
        """Build a code from the enum sets, normalizing each part.

        ``Severity``/``Component``/``Primary`` enums contribute their string
        value; an integer (or :class:`Sequence`) sequence is formatted as a
        three-digit ``NNN``. The namespace defaults to the package-wide
        :data:`NAMESPACE`, applied here once rather than per call site.
        """
        sev = severity.value if isinstance(severity, Severity) else severity
        comp = component.value if isinstance(component, Enum) else component
        prim = primary.value if isinstance(primary, Enum) else primary
        # int covers IntEnum (Sequence) too; project-specific ints are padded.
        seq = f"{int(sequence):03d}" if isinstance(sequence, int) else sequence
        return cls(sev, comp, prim, seq, namespace)

    @classmethod
    def parse(cls, code: str) -> WDPCode:
        """Parse a display-form WDP code back into its parts.

        Accepts both forms:
          - namespaced: ``peisinoe:E.Build.Section.001``
          - bare structured: ``E.Build.Section.001`` (namespace defaults to NAMESPACE)
        """
        if ":" in code:
            match = _FULL_RE.match(code)
            if match is None:
                raise ValueError(f"not a valid namespaced WDP code: {code!r}")
            return cls(
                namespace=match.group(1),
                severity=match.group(2),
                component=match.group(3),
                primary=match.group(4),
                sequence=match.group(5),
            )
        # Bare structured code (Level 0 without namespace).
        parts = code.split(".")
        if len(parts) != 4:
            raise ValueError(
                f"not a valid WDP structured code: {code!r} "
                f"(expected SEVERITY.COMPONENT.PRIMARY.SEQUENCE)"
            )
        return cls(
            severity=parts[0],
            component=parts[1],
            primary=parts[2],
            sequence=parts[3],
        )

    # --- introspection helpers -------------------------------------------

    @property
    def priority(self) -> int:
        """Severity priority per 1-SEVERITY.md §4.2 (0=Trace, 8=Error)."""
        return _SEVERITY_PRIORITY[self.severity]

    @property
    def tone(self) -> str:
        """One of 'negative', 'positive', 'neutral' (1-SEVERITY.md §6)."""
        return _SEVERITY_TONE[self.severity]

    @property
    def is_blocking(self) -> bool:
        """True for severities that halt execution (E, B)."""
        return self.severity in _BLOCKING_SEVERITIES

    @property
    def sequence_int(self) -> int:
        """Sequence as integer (e.g. '001' → 1)."""
        return int(self.sequence)

    def matches(self, pattern: str) -> bool:
        """Wildcard match against a structured-code pattern.

        Patterns use ``*`` as a wildcard per the Splunk-style examples
        in STRUCTURE.md §8.2 (e.g., ``E.Build.*``, ``C.*``). Patterns may
        optionally include the ``namespace:`` prefix.

        >>> WDPCode('E', 'Build', 'Section', '001').matches('E.Build.*')
        True
        >>> WDPCode('E', 'Build', 'Section', '001').matches('W.*')
        False
        """
        if ":" in pattern:
            ns, structured = pattern.split(":", 1)
            if ns != self.namespace:
                return False
        else:
            structured = pattern
        # `*` is a glob — matches any remaining chars (across dots).
        regex = "^" + re.escape(structured).replace(r"\*", ".+") + "$"
        return re.match(regex, str(self).split(":", 1)[1]) is not None


@dataclass(frozen=True)
class Diagnostic:
    """A structured WDP diagnostic record — at **any** severity.

    WDP is a *Diagnostic* protocol, not merely an error one: a code's
    severity may be error, warning, critical, blocked, success, completed,
    info, trace, or help. A ``Diagnostic`` is the general value that carries
    a code, a message, an optional section path, and optional structured
    fields, regardless of severity.

    Errors are the **raisable, blocking-severity subset** — see
    ``peisinoe_core.errors.PeisinoeError``, whose instances embed a
    ``Diagnostic``. Non-error severities (``W``/``S``/``K``/``I``/``T``/``H``)
    are represented as ``Diagnostic`` *values* that consumers emit, log, or
    collect; they are never raised.
    """

    code: WDPCode
    message: str = ""
    section_path: str | None = None
    fields: Mapping[str, object] = field(default_factory=dict, compare=False)

    @property
    def severity(self) -> str:
        """The single-character severity (e.g. ``"E"``, ``"W"``, ``"S"``)."""
        return self.code.severity

    @property
    def is_blocking(self) -> bool:
        """True for severities that halt execution (``E``, ``B``)."""
        return self.code.is_blocking

    def __str__(self) -> str:
        loc = f"at {self.section_path}: " if self.section_path else ""
        return f"[{self.code}] {loc}{self.message}"
