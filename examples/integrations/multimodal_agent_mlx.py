"""A multimodal *agent* (real models) returning more than text — text + an image.

Reference example — copy and adapt. NOT part of the package.

The agent uses two real open models on Apple Silicon: a text LLM (mlx-lm) writes a
caption, and an image model (mflux: Z-Image / FLUX) generates an actual picture.
Its `ModelOutput` carries both — a `Text` part and an `image/png` `Blob` — plus a
`tool_call` for the image step. We then score the *bundle* (did it produce text +
an image?) and the *agent behaviour* (did it call the image tool?).

Requires:  pip install mlx-lm mflux   (+ model downloads: ~300 MB text, ~6 GB image)
Then:      python examples/integrations/multimodal_agent_mlx.py
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from mflux.models.z_image import ZImageTurbo  # type: ignore[import-not-found]
from mlx_lm import generate as lm_generate  # type: ignore[import-not-found]
from mlx_lm import load as lm_load  # type: ignore[import-not-found]

import peisinoe_core as p
from peisinoe_tools.evals import (
    AllOf,
    EvalSpec,
    ModelOutput,
    Score,
    ScoreContext,
    Target,
    ToolCall,
    ToolCalled,
    Verdict,
    plan,
    run,
)

TEXT_MODEL = "mlx-community/Qwen2.5-0.5B-Instruct-4bit"


class MultimodalAgent:
    """text LLM (caption) + image model (picture) → an interleaved ModelOutput."""

    def __init__(self) -> None:
        self.lm, self.tok = lm_load(TEXT_MODEL)
        self.image_model = ZImageTurbo(quantize=8)

    def generate(self, messages: Sequence[p.Message]) -> ModelOutput:
        request = "\n".join(
            "".join(part.text for part in m.parts if isinstance(part, p.Text)) for m in messages
        )
        caption = lm_generate(self.lm, self.tok, prompt=request, max_tokens=40)
        png = self._render(request)
        return ModelOutput(
            content=(p.Text(caption), p.Blob("image/png", png)),
            tool_calls=(ToolCall("generate_image", {"prompt": request}),),
        )

    def _render(self, prompt: str) -> bytes:
        image = self.image_model.generate_image(seed=42, prompt=prompt, num_inference_steps=9,
                                                width=512, height=512)
        with tempfile.TemporaryDirectory() as tmp:  # mflux GeneratedImage.save() takes a path
            path = Path(tmp) / "out.png"
            image.save(path)
            return path.read_bytes()


@dataclass(frozen=True)
class ProducesImage:
    """A custom multimodal scorer: did the output include a real PNG image?"""

    metric: str = "produces_image"

    @property
    def identity(self) -> object:
        return "produces_image:v1"

    def score(self, ctx: ScoreContext) -> Score:
        images = [
            part for part in ctx.output.content
            if isinstance(part, p.Blob) and part.data.startswith(b"\x89PNG")
        ]
        return Score(self.metric, Verdict.PASS if images else Verdict.FAIL,
                     detail={"images": len(images), "caption": ctx.output.text})


def main() -> None:
    unit = p.Unit("illustrate", params=("subject",), sections=(
        p.Static("b", "Describe and illustrate: {{subject}}", tags=("t",)),
    ))
    # score the bundle (an image was produced) AND the agent behaviour (it called the tool)
    spec = EvalSpec("multimodal", Target(all_of=("t",)),
                    AllOf(ProducesImage(), ToolCalled("generate_image")))
    pl = plan(unit, [spec], domains={"subject": ["a red dragon"]})
    for result in run(unit, pl, MultimodalAgent()):
        print(f"{result.metric}: {result.score.verdict.value}  |  caption: {result.output.text!r}")
        print("content:", [getattr(pt, "media_type", "text") for pt in result.output.content])


if __name__ == "__main__":
    main()
