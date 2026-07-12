"""Connect YOUR logging / telemetry system to Peisinoe.

Reference example — copy and adapt. NOT part of the package.

Peisinoe ships no logger and never imports a telemetry SDK. Instead it
exposes three integration hooks, and you bridge them to whatever your
application already uses — stdlib ``logging`` (shown here), OpenTelemetry,
Langfuse, structlog, …:

1. **Observer events** — pass ``observer=`` to ``resolve()`` /
   ``materialize()`` and receive structured events (``ResolveBegan``,
   ``BranchSelected``, ``Resolved`` carrying the structure hash,
   ``ContentLoaded``, ``Materialized``). Events never carry content bytes,
   input values, or the instance hash — record ``result.instance_hash``
   yourself if you deliberately want exact-instance correlation (it
   correlates exact input values: more sensitive than the structure hash).
2. **Raised diagnostics** — every error carries a ``Diagnostic`` on
   ``.diagnostic``: a stable code (``peisinoe:E.Load.Manifest.003``), a
   message, an optional section path, and structured fields.
3. **Returned warnings** — ``plan(...)`` returns its warnings on
   ``EvalPlan.warnings`` as ``Diagnostic`` values (never raised).

OpenTelemetry mapping (same shapes, different sink): wrap a resolve in a
span; emit each Observer event as a span event named after the event class
with the dataclass fields as attributes; attach ``Resolved.structure_hash``
(and, if you deliberately want it, ``result.instance_hash``) as span
attributes — the run's provenance keys; record error diagnostics as span
status + an event keyed by ``str(d.code)``.

Run:  python examples/integrations/observability_logging.py
Needs the [storage] extra (pyyaml). No model, no network.
"""

from __future__ import annotations

import dataclasses
import logging
import tempfile
from pathlib import Path

import peisinoe_core as p
from peisinoe_core import Diagnostic, Event
from peisinoe_tools.evals import Contains, EvalSpec, Target, plan
from peisinoe_tools.storage import StorageError, load

# Diagnostic severity -> stdlib level (E and W are emitted today; the rest of
# the closed set is mapped for forward compatibility).
_LEVELS = {"E": logging.ERROR, "B": logging.ERROR, "C": logging.CRITICAL,
           "W": logging.WARNING, "H": logging.INFO, "S": logging.INFO,
           "K": logging.INFO, "I": logging.INFO, "T": logging.DEBUG}


class LoggingObserver:
    """Hook 1: forward every core event to a logger, fields as structured extras.

    The shape is deliberately 1:1 with a span-event emitter: event class name
    -> event name, dataclass fields -> attributes.
    """

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def on_event(self, event: Event) -> None:  # the Observer protocol
        fields = dataclasses.asdict(event)
        self._logger.info(
            "%s %s", type(event).__name__, fields,
            extra={"peisinoe_event": type(event).__name__,
                   **{f"peisinoe_{k}": v for k, v in fields.items()}},
        )


def log_diagnostic(logger: logging.Logger, d: Diagnostic) -> None:
    """Hooks 2 + 3: one Diagnostic -> one structured record.

    Filter and alert on ``str(d.code)`` — the stable event id; message text
    may be reworded between releases.
    """
    logger.log(
        _LEVELS.get(d.code.severity, logging.ERROR),
        "%s %s", d.code, d.message,
        extra={"peisinoe_code": str(d.code), "peisinoe_fields": dict(d.fields),
               "peisinoe_path": d.section_path},
    )


def main() -> None:
    logging.basicConfig(format="%(levelname)-8s %(message)s", level=logging.INFO)
    logger = logging.getLogger("myapp.telemetry")
    observer = LoggingObserver(logger)

    # -- hook 1: the resolve/materialize event stream ---------------------------
    unit = p.Unit("support", params=("tier",), sections=(
        p.Select("policy", on="tier", cases={
            "free": p.Static("f", "Basic.", tags=("safety",)),
            "pro": p.Static("pp", "Priority."),
        }, default="free"),
    ))
    r = unit.resolve({"tier": "pro"}, observer=observer)   # ResolveBegan, BranchSelected, Resolved
    r.materialize(observer=observer)                       # Materialized

    # -- hook 2: a raised error carries its Diagnostic --------------------------
    pkg = Path(tempfile.mkdtemp()) / "demo.prompt"
    pkg.mkdir()
    (pkg / "u.md").write_text("---\nparams:\n  x:\n    typo: oops\n---\nhi")
    try:
        load(pkg).unit("u")
    except StorageError as err:
        assert err.diagnostic is not None
        log_diagnostic(logger, err.diagnostic)

    # -- hook 3: plan warnings are returned, not raised -------------------------
    pl = plan(unit, [EvalSpec("m", Target(all_of=("safty",)), Contains("x"))])  # typo'd tag
    for warning in pl.warnings:
        log_diagnostic(logger, warning)


if __name__ == "__main__":
    main()
