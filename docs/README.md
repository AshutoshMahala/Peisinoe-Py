# Documentation

New here? The project **[README](../README.md)** is the overview, and the
**[tutorial](tutorial.md)** walks the whole loop end to end. Then dive in:

- **[Tutorial](tutorial.md)** — build a branching prompt, see its identity,
  author it on disk, target evals, and find the branch you missed (~15 min).
- **[Core](core.md)** — deterministic, content-addressed prompt composition:
  typed parts, the two identities, branching (`Select`/`Arrange`/`Child`),
  redaction.
- **[Storage](storage.md)** — author prompts as `.prompt` folders and load them by
  name: units (`unit.yaml`/Markdown), assemblies (`*.assembly.yaml`), versions
  (`name@version`), cross-package imports.
- **[Evals](evals.md)** — the structure-aware eval layer built on those
  identities: targeting by tags, coverage, datasets, scoring.
- **[Examples](../examples/)** — runnable scripts: zero-setup library demos
  (`core/`, `evals/`) and real-model integrations (`integrations/`).

The docs follow [Diátaxis](https://diataxis.fr): the tutorial is the
learning-oriented path, and each topic page is organized as a short *Getting
started*, *Concepts*, task-oriented *How-to*, and a light *Reference* pointer.
Per-symbol API reference is intended to be auto-generated from docstrings;
design rationale and decision history live in the project's internal
architecture notes.
