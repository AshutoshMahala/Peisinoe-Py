# Examples

Runnable scripts. Two kinds:

## Run as-is — no setup

These use only the library + a `SimulatedModel` (a mock), so they're instant,
deterministic, and need no API key or server. They're also run by
`tests/test_examples.py`, so they can't silently rot.

```bash
python examples/core/compose.py            # core: Unit/Select, the two hashes, materialize()
python examples/evals/quickstart.py        # tag → plan → run → score → coverage
python examples/evals/dataset.py           # cross rows over variants, aggregate
python examples/evals/coverage_exclude.py  # branch coverage + excluding invalid combos
```

**Storage** (needs the `[storage]` extra — the loader's YAML parser — but no model):

```bash
python examples/storage/readme_as_a_prompt.py  # this README as a .prompt package: load by
                                               # name, document vs chat, branch = identity
```

See [storage/README.md](storage/README.md) for what the package demonstrates.

## Run against a real model — needs a dependency/service

Reference adapters for the three integration modes. **Not** part of the package
(copy and adapt); each header lists what it needs. Provider APIs change, so these
may need updating.

```bash
python examples/integrations/ollama_openai.py        # any OpenAI-compatible server (Ollama/vLLM/LM Studio)
python examples/integrations/mlx_local.py            # in-process MLX        (pip install mlx-lm)
python examples/integrations/anthropic_sdk.py        # Anthropic SDK         (pip install anthropic + API key)
python examples/integrations/diffusiongemma_mlx.py   # a DIFFUSION text model (mlx-vlm; non-autoregressive)
python examples/integrations/multimodal_agent_mlx.py # an agent returning text + a real image (mlx-lm + mflux)
python examples/integrations/image_edit_mflux.py     # image + instruction -> edited image (mflux / FLUX.2)
python examples/integrations/flux_edit_mflux.py      # multi-reference image edit from flux_edit.prompt (mflux)
```

One integration needs no model at all and runs everywhere:

```bash
python examples/integrations/observability_logging.py  # bridge Observer events + diagnostics to YOUR logger
```

The last two show the design isn't text-only or autoregressive-only: a diffusion
model and a multimodal agent (text + generated image) both run through the same
pipeline with no special-casing.

The only contract a model needs is the `Model` protocol —
`generate(messages) -> ModelOutput`. Your generation settings (`temperature`,
`thinking`, …) live in your adapter; the eval layer is settings-agnostic.
