## The problem

A prompt is usually a string. Fine — until you have many (feature flags, A/B variants, tiers, few-shot permutations), and then you can't answer:

- *Which exact prompt produced this result?*
- *Did my evals exercise the `pro` branch, or only `free`?*
- *Did "the same eval" change, or just the model?*

Peisinoe answers these by treating a prompt as a **branching program** with a **content-addressed identity**, not a flat string.
