## When Peisinoe is *not* the right tool ❌

It **won't** ship a provider adapter, route to providers, stream, or score by token log-probabilities (a deliberate boundary — it scores observed output, not model internals). You bring the `Model`; the eval layer calls it and scores what it returns.
