"""Peisinoe core — deterministic, content-addressed prompt composition.

Build typed, immutable templates (:class:`Unit` / :class:`Assembly`),
resolve them against inputs, and materialize role-tagged messages — every
resolved structure and materialized instance carries a content-derived
hash stable across processes and languages. No model calls, no I/O beyond
loading referenced content, zero runtime dependencies.

Typical use::

    import peisinoe_core as p

    unit = p.Unit(
        "greeting",
        params=("name",),
        sections=(p.Static("body", p.Text("Hello {{name}}.")),),
    )
    resolved = unit.resolve({"name": "Ada"})
    resolved.structure_hash      # attribution key
    resolved.materialize()       # canonical: typed, role-tagged Messages of typed Parts
    resolved.materialize_text()  # "Hello Ada." — convenience for the text-only case
"""

from __future__ import annotations

from . import errors
from .content import Blob, Content, Input, InputValue, Ref, Scalar, Text, Value
from .hashing import HASHSPEC
from .materialize import Deferred, Message, Part, materialize, materialize_text
from .observe import (
    BranchSelected,
    ChildBound,
    ContentLoaded,
    Event,
    Materialized,
    Observer,
    ResolveBegan,
    Resolved,
)
from .redaction import REDACT, RedactionContext, Redactor, Sensitive, opaque_id, sensitive
from .resolve import ResolvedPrompt
from .sections import Arrange, Child, Param, Section, Select, Static
from .sources import ContentSource, FileSource
from .standins import StandIns
from .unit import Assembly, MessageSpec, ReachableConfig, Role, Unit
from .wdp import NAMESPACE, Diagnostic, Sequence, Severity, WDPCode

__version__ = "0.1.0"

__all__ = [
    "HASHSPEC",
    "NAMESPACE",
    "REDACT",
    "Arrange",
    "Assembly",
    "Blob",
    "BranchSelected",
    "Child",
    "ChildBound",
    "Content",
    "ContentLoaded",
    "ContentSource",
    "Deferred",
    "Diagnostic",
    "Event",
    "FileSource",
    "Input",
    "InputValue",
    "Materialized",
    "Message",
    "MessageSpec",
    "Observer",
    "Param",
    "Part",
    "ReachableConfig",
    "RedactionContext",
    "Redactor",
    "Ref",
    "ResolveBegan",
    "Resolved",
    "ResolvedPrompt",
    "Role",
    "Scalar",
    "Section",
    "Select",
    "Sensitive",
    "Sequence",
    "Severity",
    "StandIns",
    "Static",
    "Text",
    "Unit",
    "Value",
    "WDPCode",
    "__version__",
    "errors",
    "materialize",
    "materialize_text",
    "opaque_id",
    "sensitive",
]
