"""Anti-rot: run every zero-setup example and assert it doesn't raise.

The `examples/{core,evals}/` scripts use only the library + SimulatedModel, so
they run here with no network/keys. `examples/integrations/` is skipped — those
need a live model/service and are run by hand.
"""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

_EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
_RUNNABLE = sorted([*(_EXAMPLES / "core").glob("*.py"), *(_EXAMPLES / "evals").glob("*.py")])
_STORAGE = sorted((_EXAMPLES / "storage").glob("*.py"))


@pytest.mark.parametrize("script", _RUNNABLE, ids=lambda s: f"{s.parent.name}/{s.name}")
def test_example_runs(script: Path) -> None:
    runpy.run_path(str(script), run_name="__main__")


@pytest.mark.parametrize("script", _STORAGE, ids=lambda s: f"{s.parent.name}/{s.name}")
def test_storage_example_runs(script: Path) -> None:
    pytest.importorskip("yaml")  # the loader's default parser (the [storage] extra)
    runpy.run_path(str(script), run_name="__main__")


def test_observability_bridge_runs() -> None:
    # the one integration example that needs no model/service — keep it green
    pytest.importorskip("yaml")
    runpy.run_path(str(_EXAMPLES / "integrations" / "observability_logging.py"),
                   run_name="__main__")
