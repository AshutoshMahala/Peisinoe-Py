"""Section kinds — *how* content assembles.

Three kinds: :class:`Static` (fixed content), :class:`Select` (declarative
branching — the variant / feature-flag mechanism), and :class:`Child` (a
nested unit, the recursive tree node). Plus :class:`Param`, a unit's
declared input.

Each section exposes ``.sha`` (the per-node Merkle primitive), with
children replaced by *their* shas.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING

from .content import Content, InputValue, Scalar, Text, Value, normalize_value, value_canonical
from .errors import UnboundChildParam, UnknownCaseDefault, name_hint
from .hashing import hash_value

if TYPE_CHECKING:
    from .unit import Unit


@dataclass(frozen=True)
class Param:
    """A unit's declared input. ``default=None`` means required."""

    name: str
    default: Scalar | None = None
    sensitive: bool = False  # taint; never hashed (see redaction.py)


def _default_canonical(default: Scalar | None) -> object:
    return None if default is None else value_canonical(default)


def _bind_canonical(bind: Mapping[str, Value]) -> list[list[object]]:
    return sorted(([k, value_canonical(v)] for k, v in bind.items()), key=lambda kv: str(kv[0]))


def validate_bind_coverage(unit: Unit, bind: Mapping[str, Value], who: str) -> None:
    """Check a bind covers exactly the bindable params of ``unit``.

    Required (no-default) params must all be bound; no key may name a param
    the unit does not declare. Raises :class:`UnboundChildParam`.
    """
    param_names = {p.name for p in unit.params}
    required = {p.name for p in unit.params if p.default is None}
    bound = set(bind)
    missing = required - bound
    unknown = bound - param_names
    if missing:
        # an unknown bind key that resembles a missing param is likely the typo
        suffix, fields = name_hint(sorted(unknown)[0], missing) if unknown else ("", {})
        raise UnboundChildParam(
            f"{who} does not bind required param(s) {sorted(missing)} of unit "
            f"{unit.name!r}{suffix}",
            fields=fields or None,
        )
    if unknown:
        suffix, fields = name_hint(sorted(unknown)[0], param_names)
        raise UnboundChildParam(
            f"{who} binds unknown param(s) {sorted(unknown)} of unit {unit.name!r}{suffix}",
            fields=fields,
        )


class Static:
    """Fixed content: an ordered, non-empty sequence of content parts.

    Bare strings are sugar for :class:`Text`.
    """

    def __init__(self, name: str, *parts: Content | str, tags: Sequence[str] = ()) -> None:
        if not name:
            raise ValueError("Static section name must be non-empty")
        if not parts:
            raise ValueError(f"Static section {name!r} must have at least one part")
        self.name = name
        self.parts: tuple[Content, ...] = tuple(
            Text(p) if isinstance(p, str) else p for p in parts
        )
        self.tags: tuple[str, ...] = tuple(tags)  # opaque labels; never hashed

    @cached_property
    def sha(self) -> str:
        return hash_value("static", {"name": self.name, "parts": [p.sha for p in self.parts]})

    def __repr__(self) -> str:
        return f"Static(name={self.name!r}, parts={self.parts!r})"


class Select:
    """Declarative branching: the value named by ``on`` picks a case.

    ``default`` names an existing case key (used when no case matches);
    ``None`` means a non-match is an error at resolve time.
    """

    def __init__(
        self,
        name: str,
        *,
        on: str,
        cases: dict[str, Section],
        default: str | None = None,
        tags: Sequence[str] = (),
    ) -> None:
        if not name:
            raise ValueError("Select section name must be non-empty")
        if not cases:
            raise ValueError(f"Select section {name!r} must have at least one case")
        if default is not None and default not in cases:
            raise UnknownCaseDefault(
                f"Select {name!r} default {default!r} is not one of its cases {sorted(cases)}"
            )
        self.name = name
        self.on = on
        # A read-only view: mutating cases after .sha is cached would silently
        # detach the identity from the content.
        self.cases: Mapping[str, Section] = MappingProxyType(dict(cases))
        self.default = default
        self.tags: tuple[str, ...] = tuple(tags)  # opaque labels; never hashed

    @cached_property
    def sha(self) -> str:
        cases = sorted([[k, s.sha] for k, s in self.cases.items()], key=lambda kv: kv[0])
        return hash_value(
            "select",
            {"name": self.name, "on": self.on, "default": self.default, "cases": cases},
        )

    def __repr__(self) -> str:
        return f"Select(name={self.name!r}, on={self.on!r}, cases={sorted(self.cases)})"


class Child:
    """A nested unit. ``bind`` supplies the child unit's params.

    Bind values are :data:`Value`\\ s; string values may reference the
    *parent's* scope via ``{{param}}`` (validated by the parent unit).
    """

    def __init__(
        self,
        name: str,
        unit: Unit,
        bind: Mapping[str, InputValue] | None = None,
        tags: Sequence[str] = (),
    ) -> None:
        if not name:
            raise ValueError("Child section name must be non-empty")
        self.name = name
        self.unit = unit
        self.bind: Mapping[str, Value] = MappingProxyType(
            {k: normalize_value(v) for k, v in (bind or {}).items()}
        )
        self.tags: tuple[str, ...] = tuple(tags)  # opaque labels; never hashed
        validate_bind_coverage(unit, self.bind, who=f"Child {name!r}")

    @cached_property
    def sha(self) -> str:
        return hash_value(
            "child",
            {"name": self.name, "unit": self.unit.sha, "bind": _bind_canonical(self.bind)},
        )

    def __repr__(self) -> str:
        return f"Child(name={self.name!r}, unit={self.unit.name!r})"


class Arrange:
    """Ordered multi-select: an input list of keys picks items, in that order.

    Unifies "select multiple of N" (which keys appear) and "select in an order"
    (their order) — two different orders of the same keys resolve to different
    node sequences, hence different hashes. ``items`` are named like Select
    cases; the ``on`` param must resolve to a list of those keys.
    """

    def __init__(
        self, name: str, *, on: str, items: dict[str, Section], tags: Sequence[str] = ()
    ) -> None:
        if not name:
            raise ValueError("Arrange section name must be non-empty")
        if not items:
            raise ValueError(f"Arrange section {name!r} must have at least one item")
        self.name = name
        self.on = on
        self.items: Mapping[str, Section] = MappingProxyType(dict(items))
        self.tags: tuple[str, ...] = tuple(tags)  # opaque labels; never hashed

    @cached_property
    def sha(self) -> str:
        items = sorted([[k, s.sha] for k, s in self.items.items()], key=lambda kv: kv[0])
        return hash_value("arrange", {"name": self.name, "on": self.on, "items": items})

    def __repr__(self) -> str:
        return f"Arrange(name={self.name!r}, on={self.on!r}, items={sorted(self.items)})"


Section = Static | Select | Child | Arrange
