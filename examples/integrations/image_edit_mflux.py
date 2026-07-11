"""The simplest multimodal run: one image + one instruction → edited image.

Reference example — copy and adapt. NOT part of the package.

The whole prompt is ONE file, ``examples/storage/image_edit.prompt/edit.md``:

    ---
    params:
      instruction:
      image:
        type: blob
    ---
    {{instruction}}

    {{image}}

A scalar hole for the text, a typed standalone-line hole for the binary. This
script resolves it, prints the identity pair, and hands the materialized feed
to FLUX.2 Klein via mflux (weights are cached after the first run).

Run:
    python examples/integrations/image_edit_mflux.py \
        --image cat.png --prompt "turn the cat into a tiger" --out tiger.png
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from peisinoe_core import Blob, Text
from peisinoe_tools.storage import load

PKG = Path(__file__).parent.parent / "storage" / "image_edit.prompt"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="input image (png/jpg)")
    ap.add_argument("--prompt", required=True, help="edit instruction")
    ap.add_argument("--out", default="edited.png")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--quantize", type=int, default=4)
    args = ap.parse_args()

    suffix = Path(args.image).suffix.lstrip(".") or "png"
    unit = load(PKG).unit("edit")
    resolved = unit.resolve(
        {
            "instruction": args.prompt,
            "image": Blob(f"image/{suffix}", Path(args.image).read_bytes()),
        }
    )
    print(f"structure_hash: {resolved.structure_hash}")
    print(f"instance_hash : {resolved.instance_hash}")

    [message] = resolved.materialize()
    prompt = "".join(p.text for p in message.parts if isinstance(p, Text)).strip()
    blobs = [p for p in message.parts if isinstance(p, Blob)]

    exe = shutil.which("mflux-generate-flux2-edit")
    if exe is None:
        sys.exit("mflux-generate-flux2-edit not on PATH (pip install mflux)")
    with tempfile.TemporaryDirectory() as td:
        ref = Path(td) / "ref.png"
        ref.write_bytes(blobs[0].data)
        subprocess.run(
            [
                exe,
                "--prompt", prompt,
                "--image-paths", str(ref),
                "--seed", str(args.seed),
                "--quantize", str(args.quantize),
                "--output", args.out,
            ],
            check=True,
        )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
