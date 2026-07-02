"""Observability — bring-your-own.

The core emits structured events through the zero-dependency
:class:`Observer` protocol; it never imports a telemetry SDK. Bridge these
to OpenTelemetry, Langfuse, logging, or nothing.

Events carry **names, paths, hashes, and sizes — never content bytes or
input values**. Consumers who want content capture log it themselves from
objects they already hold. ``observer=None`` (the default everywhere) costs
one branch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class ResolveBegan:
    name: str
    input_names: tuple[str, ...]


@dataclass(frozen=True)
class BranchSelected:
    """A Select/Arrange picked a branch.

    ``case_key`` names the matched *case* (template content, not the input
    value) — but branching on a sensitive param necessarily discloses which
    case its value matched. Don't branch on secrets you can't afford to
    reveal at case-key granularity.
    """

    section_path: str
    on: str
    case_key: str


@dataclass(frozen=True)
class ChildBound:
    section_path: str
    param_names: tuple[str, ...]


@dataclass(frozen=True)
class Resolved:
    name: str
    structure_hash: str | None
    instance_hash: str | None


@dataclass(frozen=True)
class ContentLoaded:
    section_path: str
    media_type: str
    byte_len: int


@dataclass(frozen=True)
class Materialized:
    name: str
    message_count: int
    policy: str


Event = (
    ResolveBegan
    | BranchSelected
    | ChildBound
    | Resolved
    | ContentLoaded
    | Materialized
)


@runtime_checkable
class Observer(Protocol):
    """Receives :data:`Event`\\ s. Implementations must not raise."""

    def on_event(self, event: Event) -> None: ...
