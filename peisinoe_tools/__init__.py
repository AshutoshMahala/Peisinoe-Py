"""Peisinoe tools — sibling packages built *on* the core, depending on it.

The core (:mod:`peisinoe_core`) is a neutral, zero-dependency substrate. The
tools here are opinionated layers that consume it — knowledge flows downward
only (tools import core, never the reverse). :mod:`peisinoe_tools.evals` is the
first: eval targeting, identity, and planning.
"""

from __future__ import annotations

__version__ = "0.1.0"
