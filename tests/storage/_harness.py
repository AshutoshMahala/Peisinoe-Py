"""Shared assertion for storage-loader fixtures.

The governing contract: a loaded unit is identical *in identity* to the
hand-built one. sha is the spine — whole-template ``full_version()`` plus the
resolved ``structure_hash``/``instance_hash``. Fields deliberately excluded from
the hash but still functional (``tags``, ``sensitive``, ``Ref.uri``) get
*targeted* checks in the rung that introduces them, not a blanket deep-equality
(see architecture/StorageLoaderPlan.md §2).
"""

from __future__ import annotations

from collections.abc import Mapping

from peisinoe_core import Unit, Value


def assert_same_unit(loaded: Unit, built: Unit, inputs: Mapping[str, Value]) -> None:
    """Loaded == built by whole-template identity *and* resolved identity."""
    assert loaded.full_version() == built.full_version(), "full_version (template) differs"
    rl = loaded.resolve(inputs)
    rb = built.resolve(inputs)
    assert rl.structure_hash == rb.structure_hash, "structure_hash differs"
    assert rl.instance_hash == rb.instance_hash, "instance_hash differs"
