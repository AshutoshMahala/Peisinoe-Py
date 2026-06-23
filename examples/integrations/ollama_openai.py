"""Run an eval against a local OpenAI-compatible server (Ollama / vLLM / LM Studio).

Reference example — copy and adapt. NOT part of the package; provider APIs change,
so this may need updating. Uses only the standard library (no SDK).

Requires:  a running OpenAI-compatible server, e.g. Ollama:
    ollama pull llama3.2 && ollama serve
Then:      python examples/integrations/ollama_openai.py
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Sequence

import peisinoe_core as p
from peisinoe_tools.evals import EvalSpec, ModelOutput, Regex, Target, Usage, plan, run


def _text_of(message: p.Message) -> str:
    return "".join(part.text for part in message.parts if isinstance(part, p.Text))


class OpenAICompatModel:
    """Implements the eval `Model` protocol over any OpenAI-compatible endpoint."""

    def __init__(self, model: str, base_url: str = "http://localhost:11434/v1",
                 api_key: str = "", **params: object) -> None:
        self.model, self.base_url, self.api_key, self.params = model, base_url, api_key, params

    def generate(self, messages: Sequence[p.Message]) -> ModelOutput:
        chat = [{"role": m.role or "user", "content": _text_of(m)} for m in messages]
        body = json.dumps({"model": self.model, "messages": chat, **self.params}).encode()
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=body, headers=headers, method="POST"
        )
        with urllib.request.urlopen(request) as response:
            data = json.loads(response.read())
        message = data["choices"][0]["message"]
        return ModelOutput(
            content=(p.Text(message.get("content") or ""),),
            usage=Usage(total_tokens=data.get("usage", {}).get("total_tokens")),
        )


def main() -> None:
    unit = p.Unit("greet", params=("name",), sections=(
        p.Static("b", "Say hello to {{name}} in one short sentence.", tags=("t",)),
    ))
    pl = plan(unit, [EvalSpec("greets", Target(all_of=("t",)), Regex(r"(?i)hello"))],
              domains={"name": ["Ada"]})
    model = OpenAICompatModel("llama3.2")  # base_url="http://localhost:8000/v1" for vLLM, etc.
    for result in run(unit, pl, model):
        print(f"{result.metric}: {result.score.verdict.value}  ->  {result.output.text!r}")


if __name__ == "__main__":
    main()
