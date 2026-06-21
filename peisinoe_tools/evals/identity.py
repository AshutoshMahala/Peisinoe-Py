"""Content-addressed eval identities — the comparability backbone.

``structure_hash`` (from the core) names a prompt *variant*; it does **not**
name the eval. These helpers mint the missing identities, reusing the core's
reproducible :func:`canonical_encode` under a domain-separated eval tag:

- :func:`eval_spec_hash` — *what* was tested and how;
- :func:`plan_fingerprint` — the whole targeting plan, including a **reachable
  tag index** so moving a tag between branches (which core never hashes) is
  detected;
- :func:`run_fingerprint` — the comparability class of a run (model / params /
  harness / scorer / dataset / spec), excluding wall-clock and the run id.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from peisinoe_core import Value
from peisinoe_core.canonical import canonical_encode
from peisinoe_core.content import value_canonical

from .spec import EvalSpec, Target, _check_identity, _scorer_identity

# Versioned, domain-separated from the core's hashes (and from each tag).
_EVAL_HASHSPEC = 1


def eval_hash(tag: str, value: object) -> str:
    """SHA256 over the canonical encoding of ``value``, under an eval domain tag."""
    h = hashlib.sha256()
    h.update(f"peisinoe-eval/{_EVAL_HASHSPEC}/".encode())
    h.update(tag.encode())
    h.update(b"\x00")
    h.update(canonical_encode(value))
    return h.hexdigest()


def _target_canonical(t: Target) -> dict[str, object]:
    # Fields are already deduped + sorted by Target.__post_init__.
    return {
        "all": list(t.all_of),
        "any": list(t.any_of),
        "none": list(t.none_of),
        "pin": t.structure_hash,
    }


def eval_spec_hash(spec: EvalSpec) -> str:
    """Identity of *what was tested and how* — target + scorer + metric + dataset."""
    return eval_hash(
        "spec",
        {
            "metric": spec.metric,
            "target": _target_canonical(spec.target),
            "scorer": _scorer_identity(spec.scorer),
            "dataset_version": spec.dataset_version,
        },
    )


def canon_base(base: Mapping[str, Value] | None) -> object:
    """Canonicalize a ``base`` pin (core ``Value``s, incl. Blob/Ref/Arrange-lists)."""
    if not base:
        return None
    return {k: value_canonical(v) for k, v in sorted(base.items())}


def canon_domains(domains: Mapping[str, Sequence[Value]] | None) -> object:
    """Canonicalize enumeration ``domains`` (each value via ``value_canonical``)."""
    if not domains:
        return None
    return {k: [value_canonical(v) for v in vals] for k, vals in sorted(domains.items())}


def plan_fingerprint(
    full_version: str,
    reachable: list[dict[str, object]],
    specs: Sequence[EvalSpec],
    env: dict[str, object],
) -> str:
    """Identity of a whole targeting plan.

    Includes a **reachable tag index** (``{structure_hash, tags}`` per config),
    not just the tag set — so moving a tag between branches changes the
    fingerprint even though ``full_version`` / ``structure_hash`` / the tag set
    do not.
    """
    return eval_hash(
        "plan",
        {
            "full_version": full_version,
            "reachable": reachable,
            "specs": sorted(eval_spec_hash(s) for s in specs),
            "env": env,
        },
    )


@dataclass(frozen=True)
class EvalRunMeta:
    """The evidence trail for a run — what makes its scores comparable.

    Timestamps are caller-supplied (the core forbids a wall-clock); ``started_at``
    and a run id are evidence only and are **excluded** from
    :func:`run_fingerprint`, which captures the comparability class alone.
    """

    model_name: str
    model_params: Mapping[str, object]
    harness_name: str
    harness_version: str
    scorer_name: str
    scorer_version: str
    eval_spec_hash: str
    dataset_id: str | None
    dataset_version: str | None
    prompt_full_version: str
    started_at: str
    seed: int | None = None

    def __post_init__(self) -> None:
        _check_identity(dict(self.model_params), where="EvalRunMeta.model_params")


def run_fingerprint(meta: EvalRunMeta) -> str:
    """The comparability class of a run — excludes ``started_at`` and run id."""
    return eval_hash(
        "run",
        {
            "model_name": meta.model_name,
            "model_params": dict(meta.model_params),
            "harness": [meta.harness_name, meta.harness_version],
            "scorer": [meta.scorer_name, meta.scorer_version],
            "eval_spec_hash": meta.eval_spec_hash,
            "dataset": [meta.dataset_id, meta.dataset_version],
            "prompt_full_version": meta.prompt_full_version,
            "seed": meta.seed,
        },
    )
