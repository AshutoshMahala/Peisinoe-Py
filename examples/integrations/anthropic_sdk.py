"""Run an eval against the Anthropic API (cloud SDK).

Reference example — copy and adapt. NOT part of the package.

Note `**params`: YOUR generation settings (thinking, temperature, …) live in your
adapter — the eval layer is settings-agnostic.

Note markers: `Message.markers` is Peisinoe's opaque metadata channel (never
hashed, never interpreted by the library). THIS adapter chooses to read
`{"cache": "breakpoint"}` on a system message and place an Anthropic
`cache_control` breakpoint there — that mapping is this adapter's convention,
not Peisinoe's.

Requires:  pip install anthropic   and   export ANTHROPIC_API_KEY=...
Then:      python examples/integrations/anthropic_sdk.py
"""

from __future__ import annotations

from collections.abc import Sequence

import anthropic  # type: ignore[import-not-found]

import peisinoe_core as p
from peisinoe_tools.evals import EvalSpec, ModelOutput, Regex, Target, ToolCall, Usage, plan, run


def _text_of(message: p.Message) -> str:
    return "".join(part.text for part in message.parts if isinstance(part, p.Text))


class AnthropicModel:
    """Implements the eval `Model` protocol with the Anthropic Messages API."""

    def __init__(self, model: str, max_tokens: int = 1024, **params: object) -> None:
        self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
        self.model, self.max_tokens, self.params = model, max_tokens, params

    def generate(self, messages: Sequence[p.Message]) -> ModelOutput:
        system_blocks: list[dict[str, object]] = []
        chat = []
        for m in messages:
            if m.role == "system":
                block: dict[str, object] = {"type": "text", "text": _text_of(m)}
                if m.markers.get("cache") == "breakpoint":  # adapter convention (see module doc)
                    block["cache_control"] = {"type": "ephemeral"}
                system_blocks.append(block)
            else:
                chat.append({"role": m.role or "user", "content": _text_of(m)})
        resp = self.client.messages.create(
            model=self.model, max_tokens=self.max_tokens,
            system=system_blocks or anthropic.NOT_GIVEN, messages=chat,
            **self.params,  # your settings: thinking={...}, temperature=..., etc.
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        tools = tuple(ToolCall(b.name, b.input, b.id) for b in resp.content if b.type == "tool_use")
        return ModelOutput(
            content=(p.Text(text),), tool_calls=tools,
            usage=Usage(
                input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens
            ),
        )


def main() -> None:
    unit = p.Unit("greet", params=("name",), sections=(
        p.Static("b", "Say hello to {{name}} in one short sentence.", tags=("t",)),
    ))
    pl = plan(unit, [EvalSpec("greets", Target(all_of=("t",)), Regex(r"(?i)hello"))],
              domains={"name": ["Ada"]})
    model = AnthropicModel("claude-haiku-4-5-20251001")
    for result in run(unit, pl, model):
        print(f"{result.metric}: {result.score.verdict.value}  ->  {result.output.text!r}")


if __name__ == "__main__":
    main()
