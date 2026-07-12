"""Drive a real FLUX-family edit from the ``flux_edit.prompt`` package (mflux).

Reference example — copy and adapt. NOT part of the package.

This is the *adapter* layer the storage/core design leaves to you: it resolves
the assembly, materializes the multimodal feed, and maps **roles → model
arguments**. An adapter consumes the roles its model supports and skips the
rest — that is the design, not a workaround:

- ``prompt``      → the instruction text
- ``references``  → reference images, **in message/part order** (ordinal feed =
                    this adapter's ordering of the assembly's named holes +
                    variadic gallery)
- ``negative``    → ``--negative-prompt`` (kontext only — FLUX.2 rejects it:
                    "focus on describing what you want")
- ``brief``       → skipped (FLUX does not consume PDFs; that slot exists for
                    document-consuming models — same assembly, different adapter)

Engines (both need model weights on first run — downloaded by mflux itself):
- ``kontext``     FLUX.1 Kontext dev — ONE reference image (~7 GB at 4-bit)
- ``flux2-edit``  FLUX.2 dev — MULTIPLE reference images (much larger)

Run:
    python examples/integrations/flux_edit_mflux.py \
        --subject cat.png --scene beach.png --gallery style1.png \
        --engine kontext --out edited.png
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from peisinoe_core import Blob, Message, Ref, Text
from peisinoe_tools.storage import load

PKG = Path(__file__).parent.parent / "storage" / "flux_edit.prompt"


def _png(path: str) -> Blob:
    return Blob("image/png", Path(path).read_bytes())


def _role_text(messages: tuple[Message, ...], role: str) -> str:
    return "\n\n".join(
        "".join(part.text for part in m.parts if isinstance(part, Text))
        for m in messages
        if m.role == role
    )


def _reference_files(messages: tuple[Message, ...], tmp: Path) -> list[Path]:
    """Every binary part of every ``references`` message, in feed order."""
    out: list[Path] = []
    for m in messages:
        if m.role != "references":
            continue
        for part in m.parts:
            if isinstance(part, Blob):
                f = tmp / f"ref_{len(out)}.png"
                f.write_bytes(part.data)
                out.append(f)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--subject", required=True, help="subject image (png)")
    ap.add_argument("--scene", required=True, help="scene image (png)")
    ap.add_argument(
        "--gallery",
        nargs="*",
        default=[],
        help="style reference images; if omitted, the SUBJECT image is reused "
        "as the style reference (the assembly's gallery hole needs >= 1 value)",
    )
    ap.add_argument("--engine", choices=("kontext", "flux2-edit"), default="flux2-edit")
    ap.add_argument("--out", default="edited.png")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--quantize", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true", help="print the command, don't run")
    args = ap.parse_args()

    gallery = [_png(g) for g in args.gallery]
    if not gallery:  # a binary hole needs >= 1 value — say so, don't be silent
        print("no --gallery given; reusing the subject image as the style reference")
        gallery = [_png(args.subject)]

    edit = load(PKG)["edit"]
    resolved = edit.resolve(
        {
            "subject": _png(args.subject),
            "scene": _png(args.scene),
            "style_refs": gallery,
            "brand_pdf": Ref("application/pdf", "s3://brand/guide.pdf", fingerprint="c" * 64),
        }
    )
    # run provenance: the pair a run record would carry
    print(f"structure_hash: {resolved.structure_hash}")
    print(f"instance_hash : {resolved.instance_hash}")

    messages = resolved.materialize(policy="lazy")
    prompt = _role_text(messages, "prompt")
    negative = _role_text(messages, "negative")
    print(f"prompt        : {prompt!r}")
    print(f"negative      : {negative!r}")

    exe = shutil.which(f"mflux-generate-{args.engine}")
    if exe is None:
        sys.exit(f"mflux-generate-{args.engine} not on PATH (pip install mflux)")

    with tempfile.TemporaryDirectory() as td:
        refs = _reference_files(messages, Path(td))
        if args.engine == "kontext":  # one reference: the FIRST (the subject)
            image_args = ["--image-path", str(refs[0])]
            if negative:  # only kontext consumes the negative role
                image_args += ["--negative-prompt", negative]
        else:  # flux2-edit: all references, feed order preserved; no negative
            image_args = ["--image-paths", *map(str, refs)]
        cmd = [
            exe,
            "--prompt", prompt,
            *image_args,
            "--seed", str(args.seed),
            "--quantize", str(args.quantize),
            "--output", args.out,
        ]
        print("command       :", " ".join(cmd))
        if args.dry_run:
            print(f"(dry run — {len(refs)} reference file(s) staged, nothing executed)")
            return
        subprocess.run(cmd, check=True)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
