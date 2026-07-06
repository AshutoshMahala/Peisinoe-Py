## Install (development)

Requires Python 3.11+. MIT-licensed ([LICENSE](../LICENSE)). Not yet on PyPI — install from a checkout:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,storage]"   # ".[storage]" adds the loader's YAML parser (or bring your own)
pytest
ruff check . && mypy peisinoe_core peisinoe_tools
```

Knowledge flows downward only: `peisinoe_core` (zero-dependency composition + identity), `peisinoe_tools.evals` (the eval layer built on it), and `peisinoe_tools.storage` (an opt-in loader that compiles `.prompt` folders to the same core objects). The core stays dependency-free; only `storage` has an optional extra.
