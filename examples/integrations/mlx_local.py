"""Run an eval against an in-process MLX model (Apple Silicon).

Reference example — copy and adapt. NOT part of the package.

Requires:  pip install mlx-lm
Then:      python examples/integrations/mlx_local.py
"""

from __future__ import annotations

from collections.abc import Sequence

from mlx_lm import generate, load  # type: ignore[import-not-found]

import peisinoe_core as p
from peisinoe_tools.evals import EvalSpec, ModelOutput, Regex, Target, plan, run


def _text_of(message: p.Message) -> str:
    return "".join(part.text for part in message.parts if isinstance(part, p.Text))


class MLXModel:
    """Implements the eval `Model` protocol with an in-process MLX model."""

    def __init__(self, repo: str, **params: object) -> None:
        self.model, self.tokenizer = load(repo)
        self.params = params  # e.g. max_tokens=256

    def generate(self, messages: Sequence[p.Message]) -> ModelOutput:
        chat = [{"role": m.role or "user", "content": _text_of(m)} for m in messages]
        prompt = self.tokenizer.apply_chat_template(
            chat, add_generation_prompt=True, tokenize=False
        )
        text = generate(self.model, self.tokenizer, prompt=prompt, **self.params)
        return ModelOutput(content=(p.Text(text),))


def main() -> None:
    unit = p.Unit("greet", params=("name",), sections=(
        p.Static("b", "Say hello to {{name}} in one short sentence.", tags=("t",)),
    ))
    pl = plan(unit, [EvalSpec("greets", Target(all_of=("t",)), Regex(r"(?i)hello"))],
              domains={"name": ["Ada"]})
    model = MLXModel("mlx-community/Qwen2.5-0.5B-Instruct-4bit")
    for result in run(unit, pl, model):
        print(f"{result.metric}: {result.score.verdict.value}  ->  {result.output.text!r}")


if __name__ == "__main__":
    main()
