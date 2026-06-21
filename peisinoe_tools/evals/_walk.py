"""Structural helpers — all-tag collection and a local suggestion helper.

``collect_all_tags`` gathers every *declared* tag (reachable or not) so a target
referencing a typo'd / removed tag can be flagged. ``suggest`` is a tiny local
``difflib`` helper — the eval layer does not depend on the core's internal
``name_hint``.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable

from peisinoe_core import Arrange, Assembly, Child, Section, Select, Unit


def collect_all_tags(template: Unit | Assembly) -> frozenset[str]:
    """Every tag declared anywhere in a ``Unit`` or ``Assembly`` (reachable or not)."""
    out: set[str] = set()
    if isinstance(template, Assembly):
        for message in template.messages:
            _walk_unit(message.unit, out)
    else:
        _walk_unit(template, out)
    return frozenset(out)


def _walk_unit(unit: Unit, out: set[str]) -> None:
    for section in unit.sections:
        _walk_section(section, out)


def _walk_section(section: Section, out: set[str]) -> None:
    tags: tuple[str, ...] = getattr(section, "tags", ())
    out.update(tags)
    if isinstance(section, Select):
        for case in section.cases.values():
            _walk_section(case, out)
    elif isinstance(section, Arrange):
        for item in section.items.values():
            _walk_section(item, out)
    elif isinstance(section, Child):
        _walk_unit(section.unit, out)


def suggest(name: str, candidates: Iterable[str]) -> str:
    """A ``" (did you mean 'x'?)"`` suffix for a near-miss, or ``""``."""
    matches = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.6)
    return f" (did you mean {matches[0]!r}?)" if matches else ""
