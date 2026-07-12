"""Norway-safe coercion for manifest scalars (§18.8).

Parsers disagree on implicit typing (``10``→int, ``on``→bool). Since a param
default ``10`` vs ``"10"`` is a *different* ``structure_hash``, the loader coerces
parsed values to canonical types before building objects — and rejects the
ambiguous bool case loudly rather than mis-coercing it.
"""

from __future__ import annotations

import re

from peisinoe_core import Param, Scalar

from .errors import InvalidName, ManifestError

#: Lexical rule for unit/assembly names, part names, and roles (§4b round 3).
NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
#: Lexical rule for version labels — laxer at the front (a leading digit, so ``2``
#: and ``1.2.3`` pass); ``@``/``#`` excluded so the reference grammar is unambiguous
#: (VersionAddressing §3.1). Versions are opaque names, never ordered or parsed.
VERSION_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")


def check_name(value: str, what: str) -> str:
    """Enforce the name/label lexical rule; returns the value for chaining."""
    if not NAME_RE.match(value):
        raise InvalidName(
            f"{what} {value!r} is invalid: must match [A-Za-z_][A-Za-z0-9_.-]* "
            f"(no spaces; starts with a letter or underscore)"
        )
    return value


def check_version(value: str, what: str) -> str:
    """Enforce the version lexical rule; returns the value for chaining."""
    if not VERSION_RE.match(value):
        raise InvalidName(
            f"{what} {value!r} is invalid: must match [A-Za-z0-9_][A-Za-z0-9_.-]* "
            f"(no spaces, no '@'/'#'; a leading digit is allowed)"
        )
    return value


def coerce_version(value: object, what: str) -> str:
    """Coerce a parsed ``version:`` scalar to a canonical string, Norway-safely.

    ``str`` stays; ``int`` → ``str(int)`` (so ``version: 2`` is ``"2"``); ``bool``
    and ``float`` are rejected loudly (``version: 1.20`` would silently normalize to
    ``"1.2"`` — the class of mangling the quoting rules exist to prevent).
    """
    if isinstance(value, bool):  # bool is an int subclass — reject before int
        raise ManifestError(
            f"{what} is a bool ({value!r}); quote it (e.g. \"on\") — the Norway problem"
        )
    if isinstance(value, float):
        raise ManifestError(
            f"{what} is a float ({value!r}); quote it (e.g. \"1.20\") so YAML cannot "
            f"renormalize the digits — the Norway problem"
        )
    if isinstance(value, int):
        value = str(value)
    elif not isinstance(value, str):
        raise ManifestError(f"{what} must be a string, got {type(value).__name__}")
    return check_version(value, what)


def build_markers(spec: object, who: str) -> dict[str, str | int | bool]:
    """A ``markers:`` mapping — opaque key -> scalar metadata (never hashed).

    Peisinoe defines no marker vocabulary; values are str/int/bool and pass
    through untouched to core objects (and, for slots, to materialized
    ``Message.markers``) for BYO adapters/tooling to read. Twin of the core's
    ``peisinoe_core.unit._freeze_markers`` invariant — change both together.
    """
    if not isinstance(spec, dict):
        raise ManifestError(f"{who} 'markers' must be a mapping")
    out: dict[str, str | int | bool] = {}
    for raw_key, value in spec.items():
        key = require_str(raw_key, f"{who} marker key")
        if not isinstance(value, str | int | bool):
            raise ManifestError(
                f"{who} marker {key!r} must be a scalar (str/int/bool), "
                f"got {type(value).__name__}"
            )
        out[key] = value
    return out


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


#: The closed ``type:`` vocabulary (MultimodalInput §D6). ``blob``/``ref`` are
#: placement DIRECTIVES (a standalone-line ``{{token}}`` compiles to an Input
#: hole); ``str``/``int`` are validated-but-non-compiling categories. An unknown
#: type is a coded error — under type-driven compilation a typo like ``reff``
#: would otherwise silently keep the param textual, inverting the author's intent.
_PARAM_TYPES = frozenset({"str", "int", "blob", "ref"})
_PARAM_DETAIL_KEYS = frozenset({"type", "default", "sensitive"})


def build_params(spec: object) -> tuple[tuple[Param, ...], dict[str, str]]:
    """A ``params`` mapping (keyed by name) → (``Param``s, declared type map).

    One schema everywhere — ``unit.yaml`` and ``.md`` front-matter share it: empty
    value = required str; a mapping gives ``type``/``default``/``sensitive``.
    The type map drives the loader's binary-hole compilation; ``Param`` stays
    typeless (the core is value-driven — types never reach it).
    """
    if not isinstance(spec, dict):
        raise ManifestError("'params' must be a mapping keyed by param name")
    out: list[Param] = []
    types: dict[str, str] = {}
    for raw_name, raw_detail in spec.items():
        pname = require_str(raw_name, "param name")
        detail = {} if raw_detail is None else raw_detail  # null = empty; False/0/'' are NOT
        if not isinstance(detail, dict):
            raise ManifestError(f"param {pname!r} must be a mapping (or empty for a required str)")
        unknown = set(map(str, detail)) - _PARAM_DETAIL_KEYS
        if unknown:
            raise ManifestError(
                f"param {pname!r}: unknown key(s) {sorted(unknown)} — "
                f"a param is {{type, default, sensitive}}"
            )
        type_name = require_str(detail.get("type", "str"), f"param {pname!r} 'type'")
        if type_name not in _PARAM_TYPES:
            raise ManifestError(
                f"param {pname!r} has unknown type {type_name!r} — "
                f"one of {sorted(_PARAM_TYPES)} (blob/ref place binary Input holes)"
            )
        types[pname] = type_name
        default = detail.get("default")
        if default is not None:
            if type_name in ("blob", "ref"):
                raise ManifestError(f"binary param {pname!r} may not have a default")
            default = coerce_default(default, type_name, pname)
        raw_sensitive = detail.get("sensitive", False)
        if not isinstance(raw_sensitive, bool):
            raise ManifestError(
                f"param {pname!r} 'sensitive' must be true/false, got {raw_sensitive!r} "
                f"(a quoted string like \"false\" is not a boolean)"
            )
        out.append(Param(pname, default=default, sensitive=raw_sensitive))
    return tuple(out), types
