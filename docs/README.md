# Documentation

New here? The project **[README](../README.md)** is the overview. Then dive in:

- **[Core](core.md)** — deterministic, content-addressed prompt composition:
  typed parts, the two identities, branching (`Select`/`Arrange`/`Child`),
  redaction.
- **[Storage](storage.md)** — author prompts as `.prompt` folders and load them by
  name: units (`unit.yaml`/Markdown), assemblies (`*.prompt.yaml`), pinned imports.
- **[Evals](evals.md)** — the structure-aware eval layer built on those
  identities: targeting by tags, coverage, datasets, scoring.
- **[Examples](../examples/)** — runnable scripts: zero-setup library demos
  (`core/`, `evals/`) and real-model integrations (`integrations/`).

Each page is organized in [Diátaxis](https://diataxis.fr) sections — a short
*Getting started*, *Concepts*, task-oriented *How-to*, and a light *Reference*
pointer. Per-symbol API reference is intended to be auto-generated from
docstrings; design rationale and decision history live in the project's internal
architecture notes.
