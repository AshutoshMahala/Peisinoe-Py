"""Peisinoe storage loader — compile bundles into ``peisinoe_core`` objects.

An opt-in ``[storage]`` extra; **never** imported by ``peisinoe_core``/``evals``
(the core stays zero-dep). The loader is a *compiler*: hashing, resolution,
branching, and binding are unchanged and come entirely from the core. Design in
``architecture/Storage.md`` (sections 13-19); build plan ``StorageLoaderPlan.md``.

The intended entry (rung 7) is ``load(folder)``: point at a package folder once, then
address **assemblies and units by name** (``pkg[name]`` / ``pkg.unit(name)``) — callers
never name files. ``load_unit(path)`` is a low-level primitive (single unit from a
path) for tests and the trivial one-file case, not the public door.
"""

from __future__ import annotations

from .errors import (
    AmbiguousVersion,
    BundleNotFound,
    CircularReference,
    DuplicateUnit,
    FileMissing,
    ImportNotFound,
    InvalidRef,
    ParserUnavailable,
    PathEscape,
    RefMismatch,
    StorageError,
    UnitNotFound,
    UnknownRole,
    VersionNotFound,
)
from .package import Package, load
from .refs import ParsedRef, parse_ref
from .unit_loader import load_unit

__all__ = [
    "AmbiguousVersion",
    "BundleNotFound",
    "CircularReference",
    "DuplicateUnit",
    "FileMissing",
    "ImportNotFound",
    "InvalidRef",
    "Package",
    "ParsedRef",
    "ParserUnavailable",
    "PathEscape",
    "RefMismatch",
    "StorageError",
    "UnitNotFound",
    "UnknownRole",
    "VersionNotFound",
    "load",
    "load_unit",
    "parse_ref",
]
