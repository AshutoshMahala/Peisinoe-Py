"""Norway-safe coercion for manifest scalars (§18.8).

Parsers disagree on implicit typing (``10``→int, ``on``→bool). Since a param
default ``10`` vs ``"10"`` is a *different* ``structure_hash``, the loader coerces
parsed values to canonical types before building objects — and rejects the
ambiguous bool case loudly rather than mis-coercing it.
"""

from __future__ import annotations

from peisinoe_core import Scalar

from .errors import ManifestError


def coerce_default(value: object, type_name: str, param: str) -> Scalar:
    """Coerce a param default to a canonical ``str``/``int`` per its declared type."""
    if isinstance(value, bool):  # bool is an int subclass — reject before int/str
        raise ManifestError(
            f"param {param!r} default is a bool ({value!r}); quote ambiguous scalars "
            f"like 'on'/'off'/'yes' (the Norway problem)"
        )
    if type_name == "int":
        if isinstance(value, int):
            return value
        raise ManifestError(f"param {param!r} is type int but has a non-int default {value!r}")
    if isinstance(value, str | int):  # str (the default type): int/str → str
        return str(value)
    raise ManifestError(
        f"param {param!r} default must be a string or int, got {type(value).__name__}"
    )


def as_str_list(value: object, what: str) -> tuple[str, ...]:
    """A YAML value that must be a list of strings → tuple (quote ambiguous items)."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(
            f"{what} must be a list of strings (quote ambiguous values — the Norway problem)"
        )
    return tuple(value)


def require_str(value: object, what: str) -> str:
    """A YAML value that must be a string, else a clear ``ManifestError``."""
    if not isinstance(value, str):
        raise ManifestError(f"{what} must be a string, got {type(value).__name__}")
    return value
