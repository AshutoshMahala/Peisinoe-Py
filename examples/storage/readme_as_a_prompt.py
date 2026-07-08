"""Storage tour — this project's README, modeled as a `.prompt` package.

Runs as-is with the [storage] extra (pip install -e ".[dev,storage]"), no model,
no network. Loads `readme.prompt/`, then shows: loading by name, the two ways to
deploy the same content (a role-less document vs a chat feed), branch-changes-the-
hash, and header-declared params with scoped substitution.

    python examples/storage/readme_as_a_prompt.py
"""

from __future__ import annotations

from pathlib import Path

import peisinoe_core as p
from peisinoe_tools.storage import load

PKG = Path(__file__).resolve().parent / "readme.prompt"


def main() -> None:
    # Point at the package ONCE; everything after is by name — never a file path.
    pkg = load(PKG)
    print("assemblies:", pkg.assemblies())
    print("units:     ", pkg.units())

    # 1) A role-less DOCUMENT: one message, the whole README. The `mode` param
    #    drives a Select (when-to-use vs when-not-to) — the branch IS the identity.
    doc = pkg["identity"]
    print("assembly markers:", dict(doc.markers))  # opaque metadata; Peisinoe never reads it
    # Assembly `params:` supply defaults that binds would otherwise swallow —
    # so a defaults-only resolve works:
    print("resolve({}) length:", len(doc.resolve({}).materialize_text()), "chars (mode=use_it)")
    hashes: dict[str, str] = {}
    for mode in ("use_it", "wont_use"):
        r = doc.resolve({"mode": mode})
        text = r.materialize_text()
        hashes[mode] = r.structure_hash or ""
        print(f"\nmode={mode!r}: 1 role-less message, {len(text)} chars")
        print(f"  structure_hash: {hashes[mode][:24]}…")
    assert hashes["use_it"] != hashes["wont_use"], "different branch → different identity"
    print("\n✅ the two modes are distinct, attributable prompts")

    # 2) Header-declared params (front-matter `params:`) scope substitution:
    #    declared names are holes; undeclared {{tokens}} stay literal.
    note = pkg.unit("audience_note")
    print("\naudience_note (defaults):", note.resolve({}).materialize_text())
    print("audience_note (bound):   ",
          note.resolve({"audience": "researchers"}).materialize_text())

    # 3) The SAME content deployed as a CHAT feed: README as system context,
    #    plus a user question. Roles are labels on assembly parts.
    chat = pkg["ask"]
    msgs = chat.resolve({"question": "When should I use Peisinoe?"})  # mode defaults
    for message in msgs.materialize():
        text = "".join(part.text for part in message.parts if isinstance(part, p.Text))
        preview = text[:70].replace("\n", " ")
        mark = f" markers={dict(message.markers)}" if message.markers else ""
        print(f"[{message.role}] {len(text):>5} chars{mark} | {preview}…")


if __name__ == "__main__":
    main()
