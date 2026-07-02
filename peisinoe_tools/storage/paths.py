"""Safe path resolution within a unit-bundle root.

`unit.yaml` paths are bundle-root-relative; the loader refuses absolute paths
and any ``..`` that escapes the bundle root (§18.7).
"""

from __future__ import annotations

from pathlib import Path

from .errors import PathEscape


def safe_join(root: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``root``; refuse absolute paths and escapes."""
    if Path(rel).is_absolute():
        raise PathEscape(f"absolute path not allowed: {rel!r}", path=rel)
    root_resolved = root.resolve()
    candidate = (root_resolved / rel).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise PathEscape(f"path escapes bundle root: {rel!r}", path=rel)
    return candidate
