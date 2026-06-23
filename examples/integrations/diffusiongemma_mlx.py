"""Run an eval against a *diffusion* text model — DiffusionGemma via mlx-vlm.

Reference example — copy and adapt. NOT part of the package.

This exists to show that a **non-autoregressive** model (diffusion: it refines the
whole text while working, not left-to-right) runs through the eval pipeline with
no special-casing — the layer is agnostic to *how* a model generates; it scores
the final output.

Requires:  pip install mlx-vlm   (and ~13 GB downloaded on first run)
Then:      python examples/integrations/diffusiongemma_mlx.py
"""

from __future__ import annotations

from collections.abc import Sequence

from mlx_vlm import apply_chat_template, generate, load  # type: ignore[import-not-found]
from mlx_vlm.utils import load_config  # type: ignore[import-not-found]

import peisinoe_core as p
from peisinoe_tools.evals import EvalSpec, ModelOutput, Regex, Target, plan, run

MODEL_ID = "mlx-community/diffusiongemma-26B-A4B-it-4bit"


class DiffusionGemma:
    """A diffusion (non-autoregressive) text model behind the eval `Model` protocol."""

    def __init__(self, model_id: str = MODEL_ID, max_tokens: int = 48) -> None:
        self.model, self.processor = load(model_id)
        self.config = load_config(model_id)
        self.max_tokens = max_tokens

    def generate(self, messages: Sequence[p.Message]) -> ModelOutput:
        prompt = "\n\n".join(
            "".join(part.text for part in m.parts if isinstance(part, p.Text)) for m in messages
        )
        formatted = apply_chat_template(self.processor, self.config, prompt, num_images=0)
        result = generate(self.model, self.processor, formatted, max_tokens=self.max_tokens,
                          verbose=False)
        return ModelOutput(content=(p.Text(getattr(result, "text", str(result))),))


def main() -> None:
    unit = p.Unit("greet", params=("name",), sections=(
        p.Static("b", "Say hello to {{name}} in one short sentence.", tags=("t",)),
    ))
    pl = plan(unit, [EvalSpec("greets", Target(all_of=("t",)), Regex(r"(?i)hello"))],
              domains={"name": ["Ada"]})
    print("loading diffusiongemma (first run downloads ~13 GB)…")
    for result in run(unit, pl, DiffusionGemma()):
        print(f"{result.metric}: {result.score.verdict.value}  ->  {result.output.text!r}")


if __name__ == "__main__":
    main()
