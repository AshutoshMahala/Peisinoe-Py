"""FLUX-style multimodal prompt — binary holes + variadic references.

The ``flux_edit.prompt`` package feeds a diffusion editor everything it takes:
text (``prompt``/``negative`` roles), two NAMED reference images (``subject``/
``scene`` — positions with distinct meanings get their own params), a VARIADIC
style gallery (one ``{{refs}}`` hole in a bare ``.md``, fed a list — "up to 8
refs" is one param), and a brand-brief PDF placed by a standalone-line
``{{brand_pdf}}`` hole.

Identity headline: 1 vs 3 gallery refs is the SAME variant — ``structure_hash``
(and ``full_version``) never see values; order and content live in
``instance_hash``.

Run:  python examples/storage/flux_edit_multimodal.py
Needs the [storage] extra (pyyaml). No model call — the output is the
materialized multimodal feed an adapter would hand to FLUX.
"""

from __future__ import annotations

from pathlib import Path

from peisinoe_core import Blob, Deferred, Ref, Text
from peisinoe_tools.storage import load

PKG = Path(__file__).parent / "flux_edit.prompt"


def _fake_png(tag: bytes) -> Blob:
    return Blob("image/png", b"\x89PNG\r\n\x1a\n" + tag)


def main() -> None:
    edit = load(PKG)["edit"]

    subject, scene = _fake_png(b"subject"), _fake_png(b"scene")
    brand = Ref("application/pdf", "s3://brand/guidelines.pdf", fingerprint="c" * 64)
    gallery_1 = [_fake_png(b"style-a")]
    gallery_3 = [_fake_png(b"style-a"), _fake_png(b"style-b"), _fake_png(b"style-c")]

    base = {"subject": subject, "scene": scene, "brand_pdf": brand}
    r1 = edit.resolve({**base, "style_refs": gallery_1})
    r3 = edit.resolve({**base, "style_refs": gallery_3})

    print("structure_hash (1 ref) :", r1.structure_hash[:16], "…")
    print("structure_hash (3 refs):", r3.structure_hash[:16], "…")
    assert r1.structure_hash == r3.structure_hash, "1-vs-N must be ONE variant"
    assert r1.instance_hash != r3.instance_hash, "values (and count) are instance data"
    print("same variant, different instance ✓  (count lives in instance_hash)")

    print("\nmaterialized feed (lazy — the PDF stays a Deferred ref):")
    for msg in r3.materialize(policy="lazy"):
        kinds = ", ".join(
            "Text" if isinstance(p, Text) else
            "Deferred" if isinstance(p, Deferred) else
            type(p).__name__
            for p in msg.parts
        )
        print(f"  [{msg.role}] {kinds}")


if __name__ == "__main__":
    main()
