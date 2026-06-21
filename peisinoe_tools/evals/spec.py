"""Eval specs — *what* is tested and *which* variants it targets.

A :class:`Target` is a declarative tag predicate over the opaque labels the core
collects per reachable config. An :class:`EvalSpec` pairs a target with a stable
metric name, a **scorer**, and a dataset version; :class:`Exclude` declares
invalid combinations. The scorer may be an *executable*
:class:`~peisinoe_tools.evals.scoring.Scorer` (whose ``.identity`` is hashed and
whose ``.score()`` runs in the runner) or a bare identity value
(``"name:version"`` / declarative data). Either way the spec itself runs no
model — identity hashing happens here, execution in the runner. All
content-addressable (see ``architecture/EvalsTier1Plan.md``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from peisinoe_core import ReachableConfig
from peisinoe_core.canonical import canonical_encode

# A value canonical_encode accepts: None | int | str | list | dict[str, ...].
# NOT float or bool (canonical rejects them — encode decimals as str, bools as
# 1/0) and NOT an arbitrary object (e.g. an accidental callable). Documentation
# alias; ``_check_identity`` enforces it at runtime.
IdentityValue = object


def _scorer_identity(scorer: object) -> object:
    """A `Scorer`'s hashable ``identity``, or the value itself if it is a bare identity.

    Lets `EvalSpec.scorer` accept either an executable `Scorer` (whose ``.identity``
    is hashed — so what runs and what was hashed never drift) or a plain
    ``"name:version"`` / declarative-data identity (1a back-compat). Duck-typed to
    avoid importing the scoring layer here.
    """
    identity = getattr(scorer, "identity", None)
    if identity is not None and callable(getattr(scorer, "score", None)):
        return identity
    return scorer


def _check_identity(value: object, *, where: str) -> None:
    """Raise a clear error unless ``value`` is a canonical :data:`IdentityValue`."""
    if isinstance(value, bool):  # before int — bool subclasses int
        raise TypeError(f"{where}: bool is not allowed (encode as 1/0)")
    if value is None or isinstance(value, (int, str)):
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _check_identity(item, where=where)
        return
    if isinstance(value, dict):
        for key, val in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{where}: dict keys must be str, got {type(key).__name__}")
            _check_identity(val, where=where)
        return
    if isinstance(value, float):
        raise TypeError(f"{where}: float is not allowed (encode decimals as str)")
    raise TypeError(f"{where}: not an identity value: {type(value).__name__}")


@dataclass(frozen=True)
class Target:
    """A declarative tag predicate, or an exact ``structure_hash`` pin.

    ``all_of`` / ``any_of`` / ``none_of`` constrain the tags reachable in a
    config; ``structure_hash`` pins one exact variant (and may **not** be
    combined with tag predicates — that would be ambiguous). Fields are
    normalized (deduped + sorted) at construction so semantically identical
    targets hash identically.
    """

    all_of: tuple[str, ...] = ()
    any_of: tuple[str, ...] = ()
    none_of: tuple[str, ...] = ()
    structure_hash: str | None = None

    def __post_init__(self) -> None:
        for name in ("all_of", "any_of", "none_of"):
            vals = tuple(getattr(self, name))
            if not all(isinstance(v, str) for v in vals):
                raise TypeError(f"Target.{name}: all entries must be str")
            object.__setattr__(self, name, tuple(sorted(set(vals))))  # dedupe + sort
        if set(self.all_of) & set(self.none_of):
            raise ValueError("Target: all_of and none_of overlap (contradiction)")
        if self.structure_hash is not None and (self.all_of or self.any_of or self.none_of):
            raise ValueError(
                "Target: a structure_hash pin cannot be combined with tag predicates"
            )

    def matches(self, tags: frozenset[str], structure_hash: str) -> bool:
        """True if a config with these ``tags`` / ``structure_hash`` is targeted."""
        if self.structure_hash is not None:
            return structure_hash == self.structure_hash
        live = set(tags)
        if not set(self.all_of) <= live:
            return False
        if self.any_of and not (set(self.any_of) & live):
            return False
        return not (set(self.none_of) & live)


@dataclass(frozen=True)
class EvalSpec:
    """One eval: a metric name, a target, a scorer, a dataset version.

    ``scorer`` is either an executable
    :class:`~peisinoe_tools.evals.scoring.Scorer` (its ``.identity`` is hashed and
    its ``.score()`` runs in the runner) or a bare identity value — a
    ``"name:version"`` str for opaque code, or declarative-assertion data. The
    hashed identity (``.identity`` if executable, else the value) must be a
    canonical :data:`IdentityValue`.
    """

    metric: str
    target: Target
    scorer: IdentityValue
    dataset_version: str | None = None

    def __post_init__(self) -> None:
        if not self.metric:
            raise ValueError("EvalSpec.metric must be non-empty")
        _check_identity(_scorer_identity(self.scorer), where="EvalSpec.scorer")


@dataclass(frozen=True)
class Exclude:
    """A declared-invalid-combination filter — bring-your-own validity.

    The system knows what is *reachable*, not what is *valid*: ``predicate``
    returns ``True`` for a config to drop as invalid (e.g. a free tier in the EU
    region — reachable, but business-impossible, and unexpressible via per-param
    domains). ``key`` is the rule's *identity* (e.g. ``"valid-combos:v1"``),
    hashed into the plan fingerprint so changing the rule re-plans; the predicate
    itself is not hashable, so **bump ``key`` when the rule's behavior changes**
    (the same discipline as an opaque scorer).
    """

    key: str
    predicate: Callable[[ReachableConfig], bool] = field(compare=False)

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("Exclude.key must be non-empty")

    @classmethod
    def combos(
        cls, combos: Sequence[Mapping[str, str] | Sequence[tuple[str, str]]]
    ) -> Exclude:
        """A **content-addressed** exclude from declared forbidden combinations.

        Each combo is a ``{section_path: value}`` mapping (or a sequence of
        ``(path, value)`` pairs — use that form to repeat a path). A config is
        dropped if it matches **any** combo: every pair must hold, where a pair
        matches a **Select** by equality and an **Arrange** by *item-membership*.

        **Arrange matching is item-membership, not exact order** — ``{"body": "b"}``
        drops any order *containing* ``b``, regardless of position. It cannot
        express "exact order ``[a, b]``"; to require *both* ``a`` **and** ``b``,
        pass repeated pairs ``[("body", "a"), ("body", "b")]`` (a dict can't —
        keys collapse). For exact order, use the predicate form.

        The ``key`` is derived from the combos' content, so identical combos (any
        order, with duplicates) yield the same ``key`` — no manual versioning. An
        empty combination is **rejected** (it would match every config).
        """
        seen: set[tuple[tuple[str, str], ...]] = set()
        for combo in combos:
            items: Iterable[tuple[str, str]] = (
                combo.items() if isinstance(combo, Mapping) else combo
            )
            pairs = tuple(
                sorted((_combo_str(k, "path"), _combo_str(v, "value")) for k, v in items)
            )
            if not pairs:
                raise ValueError(
                    "Exclude.combos: an empty combination matches every config; "
                    "pass at least one (path, value) pair"
                )
            seen.add(pairs)
        normalized = sorted(seen)
        payload = canonical_encode([[list(pair) for pair in combo] for combo in normalized])
        key = "combos:" + hashlib.sha256(payload).hexdigest()

        def predicate(config: ReachableConfig) -> bool:
            return any(_config_matches_combo(config, combo) for combo in normalized)

        return cls(key=key, predicate=predicate)


def _combo_str(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"Exclude.combos: {what} must be str, got {type(value).__name__}")
    return value


def _config_matches_combo(config: ReachableConfig, combo: tuple[tuple[str, str], ...]) -> bool:
    """True if every (path, value) holds — equality for a Select, membership for an Arrange."""
    for path, value in combo:
        selection = config.selections.get(path)
        if isinstance(selection, list):
            if value not in selection:
                return False
        elif selection != value:
            return False
    return True
