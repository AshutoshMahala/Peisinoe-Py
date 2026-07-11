"""Phase 7 — golden test vectors (the cross-language conformance contract).

``compute_vectors()`` is the single source of truth for the expected
canonical encodings and hashes. The committed ``testvectors/core.json``
pins those values: any change to the encoding or hashing makes this test
fail, which must be accompanied by a HASHSPEC bump and a regenerated file.

Regenerate with::

    python -m tests.gen_vectors    # see tests/gen_vectors.py
"""

from __future__ import annotations

import json
from pathlib import Path

from peisinoe_core import (
    Assembly,
    Blob,
    Input,
    MessageSpec,
    Param,
    RedactionContext,
    Ref,
    Select,
    Static,
    Text,
    Unit,
    opaque_id,
)
from peisinoe_core.canonical import canonical_encode
from peisinoe_core.hashing import HASHSPEC

VECTORS_PATH = Path(__file__).resolve().parent.parent / "testvectors" / "core.json"

_ENCODING_VALUES: list[object] = [
    None,
    0,
    123,
    -5,
    "hi",
    "café",
    "🎉",
    [],
    {},
    [1, "a"],
    {"b": 1, "a": 2},
    {"on": "tier", "cases": [["free", "x"], ["pro", "y"]]},
]


def _vector_unit() -> Unit:
    rules = Select(
        "rules",
        on="tier",
        cases={
            "free": Static("free", "Be brief."),
            "pro": Static("pro", Text("Extended, limit {{limit}}.")),
        },
        default="free",
    )
    return Unit(
        "SystemPrompt",
        params=("tier", "name", "img", Param("limit", default="10")),
        sections=(
            Static("heading", Text("You assist {{name}}.")),
            rules,
            Static("pic", Input("img")),
        ),
    )


def _vector_assembly() -> Assembly:
    return Assembly(
        "support",
        messages=(
            MessageSpec(
                "system",
                _vector_unit(),
                bind={"tier": "{{tier}}", "name": "{{name}}", "img": "{{img}}"},
            ),
        ),
    )


def _vector_assembly_with_params() -> Assembly:
    # Locks the NEW hash shape: an assembly whose payload includes "params"
    # (omit-when-empty keeps assembly_full_version above byte-identical).
    return Assembly(
        "support",
        messages=(
            MessageSpec(
                "system",
                _vector_unit(),
                bind={"tier": "{{tier}}", "name": "{{name}}", "img": "{{img}}"},
            ),
        ),
        params=(Param("tier", default="free"),),
    )


def compute_vectors() -> dict[str, object]:
    encoding = [{"value": v, "hex": canonical_encode(v).hex()} for v in _ENCODING_VALUES]
    content_shas = {
        "text_hello": Text("hello").sha,
        "text_raw": Text("x {{y}}", raw=True).sha,
        "blob_png": Blob("image/png", b"\x89PNG\r\n").sha,
        "ref": Ref("image/png", "s3://b/x.png", fingerprint="a" * 64).sha,
        "input": Input("img").sha,
    }
    unit = _vector_unit()
    img = Ref("image/png", "s3://b/pic.png", fingerprint="b" * 64)
    r = unit.resolve({"tier": "pro", "name": "Ada", "img": img})
    resolve = {
        "structure_hash": r.structure_hash,
        "instance_hash": r.instance_hash,
        "selections": r.selections,
    }
    # Locks the binary-sequence instance shape ({"in": [...]}, an ARRAY where the
    # single case is an object) — same unit/branch as `resolve`, so the golden
    # file itself pins the 1-vs-N invariant: structure_hash equals resolve's.
    seq = unit.resolve(
        {
            "tier": "pro",
            "name": "Ada",
            "img": (Blob("image/png", b"\x89PNG\r\n"), img),
        }
    )
    input_binary_seq = {
        "structure_hash": seq.structure_hash,
        "instance_hash": seq.instance_hash,
    }
    # opaque_id tokens — the cross-language lock for the correlatable redactor.
    opaque_redaction = {
        "ascii": opaque_id(RedactionContext(value="ada@example.com", kind="text")),
        "unicode": opaque_id(RedactionContext(value="café", kind="text")),
        "int": opaque_id(RedactionContext(value=42, kind="text")),
    }
    return {
        "hashspec": HASHSPEC,
        "encoding": encoding,
        "content_shas": content_shas,
        "unit_full_version": unit.full_version(),
        "assembly_full_version": _vector_assembly().full_version(),
        "assembly_with_params_full_version": _vector_assembly_with_params().full_version(),
        "resolve": resolve,
        "input_binary_seq": input_binary_seq,
        "opaque_redaction": opaque_redaction,
    }


def test_vectors_match_golden() -> None:
    assert VECTORS_PATH.exists(), f"missing golden vectors at {VECTORS_PATH}"
    golden = json.loads(VECTORS_PATH.read_text())
    assert golden["hashspec"] == HASHSPEC
    assert compute_vectors() == golden


def test_vectors_are_nontrivial() -> None:
    v = compute_vectors()
    assert len(v["encoding"]) >= 10  # type: ignore[arg-type]
    assert len(v["content_shas"]) >= 5  # type: ignore[arg-type]
    assert len(v["opaque_redaction"]) >= 3  # type: ignore[arg-type]
