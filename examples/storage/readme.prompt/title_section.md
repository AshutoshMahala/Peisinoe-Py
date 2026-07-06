# Peisinoe

**Deterministic, content-addressed prompt composition — with a structure-aware eval layer.**

Peisinoe builds prompts from typed, immutable values — in Python, or authored as files on disk and **loaded by name** — and gives every resolved prompt a content hash that is stable across processes and languages. Because the prompt's *structure* is explicit, you can enumerate its variants, target evals at them, and measure which parts your tests actually exercise.

It **produces prompts and scores their outputs.** The core never calls a model; the eval layer calls a bring-your-own `Model` you pass in and scores what it returns. What Peisinoe itself never does: ship a provider adapter, route, stream, or add a network dependency. That restraint is the point — a prompt with a real *identity* can be attributed, cached, diffed, covered, and compared. Zero runtime dependencies.
