## What makes it different

If it feels unfamiliar, that's because it inverts a few defaults:

- **Prompt as a *program*, not a string** — it branches, and the branch space is enumerable.
- **Identity is *content-addressed*, not named/versioned** — "the same prompt" means the same bytes, not the same label.
- **Target by *intent*, not *position*** — evals point at tags (what a block is *about*), not block names (where it *is*).
- **You ask "what did I *cover*?", not just "did it *pass*?"** — coverage of a prompt's decision tree, which flat-string tools can't phrase.
- **Record, don't control** — the eval layer scores what a bring-your-own model returns; it never drives the model (so it works unchanged with multi-modal output, agents, even diffusion models).
