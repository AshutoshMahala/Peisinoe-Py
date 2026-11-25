# Documentation

By what you want to do:

- **Learn the model** → the [tutorial](tutorial.md) (~15 min, end to end).
- **Compose prompts in Python** → [Core](core.md).
- **Author prompts as files** → [Storage](storage.md).
- **Evaluate variants and measure coverage** → [Evals](evals.md).
- **Look up exact behavior** → [reference/](reference/): the
  [package format](reference/storage-schema.md),
  [diagnostics](reference/diagnostics.md), and the
  [compatibility contract](reference/compatibility.md).

In more detail:

- **[Tutorial](tutorial.md)** — build a branching prompt, see its identity,
  author it on disk, target evals, and find the branch you missed (~15 min).
- **[Core](core.md)** — deterministic, content-addressed prompt composition:
  typed parts, the two identities, branching (`Select`/`Arrange`/`Child`),
  redaction, stand-ins.
- **[Storage](storage.md)** — author prompts as `.prompt` folders and load them by
  name: units (`unit.yaml`/Markdown), assemblies (`*.assembly.yaml`), typed binary
  holes, versions (`name@version`), cross-package imports.
- **[Evals](evals.md)** — the structure-aware eval layer built on those
  identities: targeting by tags, coverage, datasets, scoring.
- **[Examples](../examples/)** — runnable scripts: zero-setup library demos
  (`core/`, `evals/`) and real-model integrations (`integrations/`).

Each topic page is organized as a short *Getting started*, *Concepts*,
task-oriented *How-to*, and a *Reference* pointer. Every public symbol
carries a docstring (`peisinoe_core.__all__`, `peisinoe_tools.*.__all__`).
