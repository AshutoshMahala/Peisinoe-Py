"""Runtime contract — what a model returns, typed and multi-modal.

The eval layer **records and scores; it does not control**. A :class:`Model` is
bring-your-own (a protocol); :class:`ModelOutput` is what it returns. Output is
**not text-only**: ``content`` is core ``Part``s (text *and* binary), with
``tool_calls`` and an optional agent ``transcript``; ``.text`` is a convenience
for the common text case, never the canonical form.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from peisinoe_core import Message, Part, Text


@dataclass(frozen=True)
class ToolCall:
    """A tool invocation the model requested (as reported by the harness)."""

    name: str
    arguments: Mapping[str, object] = field(default_factory=dict)
    id: str | None = None


@dataclass(frozen=True)
class Step:
    """One step of an agent trajectory — typed content, not text-only."""

    role: str
    content: tuple[Part, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class Usage:
    """Cost / latency / token evidence — populated by the harness if it reports it."""

    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost: float | None = None
    finish_reason: str | None = None


@dataclass(frozen=True)
class ModelOutput:
    """A model's observed result — typed content, tool calls, transcript, usage."""

    content: tuple[Part, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    transcript: tuple[Step, ...] | None = None  # None = no trajectory reported; () = reported empty
    usage: Usage = field(default_factory=Usage)

    @classmethod
    def from_text(cls, text: str) -> ModelOutput:
        """Convenience for the text-only case — wraps ``text`` in a single part."""
        return cls(content=(Text(text),))

    @property
    def text(self) -> str:
        """Concatenated text of the text parts — a convenience, not the canonical form."""
        return "".join(part.text for part in self.content if isinstance(part, Text))


@runtime_checkable
class Model(Protocol):
    """Bring-your-own model. The eval layer calls it; it never controls it."""

    def generate(self, messages: Sequence[Message]) -> ModelOutput: ...


@dataclass
class SimulatedModel:
    """A deterministic stand-in — ``respond`` maps the input messages to an output."""

    respond: Callable[[Sequence[Message]], ModelOutput]

    def generate(self, messages: Sequence[Message]) -> ModelOutput:
        return self.respond(tuple(messages))

    @classmethod
    def fixed(cls, output: ModelOutput) -> SimulatedModel:
        """Always return ``output``."""
        return cls(lambda _messages: output)

    @classmethod
    def echo(cls) -> SimulatedModel:
        """Return the concatenated text of the input messages."""

        def respond(messages: Sequence[Message]) -> ModelOutput:
            text = "".join(
                part.text
                for message in messages
                for part in message.parts
                if isinstance(part, Text)
            )
            return ModelOutput.from_text(text)

        return cls(respond)
