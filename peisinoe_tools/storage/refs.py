"""Load-time reference grammar — ``name@version#hash`` (VersionAddressing §3.3).

A *reference* addresses a unit or assembly at load time. It is never written to a
file (the authored surface carries only a bare ``version:`` label; ``@``/``#`` exist
only in calls). One parser, one home — everything string-shaped (``pkg[...]``, a
CLI, a someday registry) routes through :func:`parse_ref`.

    ref     := name ( '@' version )? ( '#' hash )?
    name    := NAME_RE          (the unit/assembly lexical rule)
    version := VERSION_RE       (a leading digit allowed; opaque)
    hash    := [0-9a-f]{8,64}   (a prefix of full_version(); full digest allowed)

``@version`` *selects* among coexisting versions; ``#hash`` *verifies* (never
selects — a working tree contains only what it contains). ``@`` must precede ``#``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .coerce import NAME_RE, VERSION_RE
from .errors import InvalidRef

#: A ``full_version()`` digest is 64 lowercase hex chars; a reference may give any
#: prefix of 8+ (32 bits — birthday collision far past package scale; §3.3).
_HASH_RE = re.compile(r"[0-9a-f]{8,64}\Z")


@dataclass(frozen=True)
class ParsedRef:
    """A parsed load-time reference. ``version``/``sha`` are ``None`` when absent."""

    name: str
    version: str | None = None
    sha: str | None = None


def check_sha(value: str, what: str) -> str:
    """Validate a reference hash: 8-64 lowercase hex chars (a ``full_version`` prefix)."""
    if not _HASH_RE.match(value):
        raise InvalidRef(
            f"{what} {value!r} is not a valid hash: 8-64 lowercase hex chars "
            f"(a prefix of the 64-char full_version digest)"
        )
    return value


def parse_ref(text: str) -> ParsedRef:
    """Parse ``name``/``name@version``/``name#hash``/``name@version#hash``.

    A bare ``name`` (no separators) returns ``ParsedRef(name)`` — the common case.
    Malformed refs raise :class:`~peisinoe_tools.storage.errors.InvalidRef` with a
    reason (empty part, repeated separator, ``#`` before ``@``, bad characters).
    """
    if not isinstance(text, str) or not text:
        raise InvalidRef("a reference must be a non-empty string")
    if text.count("#") > 1:
        raise InvalidRef(f"reference {text!r} has more than one '#'")
    if text.count("@") > 1:
        raise InvalidRef(f"reference {text!r} has more than one '@'")

    head, hsep, sha = text.partition("#")
    if hsep and "@" in sha:
        raise InvalidRef(f"reference {text!r}: '@version' must come before '#hash'")
    name, asep, version = head.partition("@")

    if not NAME_RE.match(name):
        raise InvalidRef(
            f"reference {text!r}: name {name!r} must match [A-Za-z_][A-Za-z0-9_.-]*"
        )
    if asep:
        if not version:
            raise InvalidRef(f"reference {text!r}: '@' with an empty version")
        if not VERSION_RE.match(version):
            raise InvalidRef(
                f"reference {text!r}: version {version!r} must match "
                f"[A-Za-z0-9_][A-Za-z0-9_.-]*"
            )
    if hsep:
        if not sha:
            raise InvalidRef(f"reference {text!r}: '#' with an empty hash")
        check_sha(sha, f"reference {text!r} hash")

    return ParsedRef(name, version or None, sha or None)
