"""Executable documentation checks.

Two guards, born of review findings that ruff/mypy/pytest cannot catch:

1. every ``python`` fence in the public docs must parse (a stray ``…`` or
   pseudo-code breaks a reader's copy-paste);
2. the tutorial's on-disk package must actually load and match the hand-built
   unit's identity — the file contents used here are asserted to appear
   VERBATIM in ``docs/tutorial.md``, so editing the tutorial without updating
   this test (or vice versa) fails loudly.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PUBLIC_DOCS = [REPO / "README.md", *sorted((REPO / "docs").rglob("*.md"))]

_FENCE_RE = re.compile(r"```python\n(.*?)```", re.DOTALL)


def _python_fences(path: Path) -> list[str]:
    return _FENCE_RE.findall(path.read_text())


@pytest.mark.parametrize("doc", PUBLIC_DOCS, ids=lambda p: str(p.relative_to(REPO)))
def test_python_fences_parse(doc: Path) -> None:
    for i, fence in enumerate(_python_fences(doc)):
        try:
            ast.parse(fence)
        except SyntaxError as exc:  # pragma: no cover - the assertion message matters
            pytest.fail(f"{doc.name} python fence #{i + 1} does not parse: {exc}\n{fence}")


# --- the tutorial package, verbatim ------------------------------------------

TUTORIAL = REPO / "docs" / "tutorial.md"

UNIT_YAML = """\
name: support          # the unit's one name: its identity AND its package address
params:
  tier:
    type: str
  question:
    type: str
sections:
  - name: greeting
    text: "You are a support assistant."
  - name: policy
    type: Select
    on: tier
    cases:
      free: tiers/free.md
      pro:  tiers/pro.md
    default: free
  - name: task
    text: "Answer this question: {{question}}"
"""

FREE_MD = "Offer basic help.\n"

PRO_MD = """\
---
tags: [escalation]
---
Offer priority help. Always mention escalation.
"""

USER_MD = "{{question}}\n"

ASSEMBLY_YAML = """\
name: triage
parts:
  - name: context
    role: system
    unit: support
    bind:
      tier: "{{tier}}"
      question: "{{question}}"
  - name: ask
    role: user
    unit: user_message
    bind:
      question: "{{question}}"
"""


def test_tutorial_package_loads_with_the_same_identity(tmp_path: Path) -> None:
    pytest.importorskip("yaml")
    import peisinoe_core as p
    from peisinoe_tools.storage import load

    # sync guard: these exact file bodies must appear in the tutorial
    doc = TUTORIAL.read_text()
    for blob in (UNIT_YAML, PRO_MD, ASSEMBLY_YAML):
        assert blob.rstrip("\n") in doc, "tutorial and test have drifted — sync them"

    pkg_dir = tmp_path / "support.prompt"
    (pkg_dir / "support" / "tiers").mkdir(parents=True)
    (pkg_dir / "support" / "unit.yaml").write_text(UNIT_YAML)
    (pkg_dir / "support" / "tiers" / "free.md").write_text(FREE_MD)
    (pkg_dir / "support" / "tiers" / "pro.md").write_text(PRO_MD)
    (pkg_dir / "user_message.md").write_text(USER_MD)
    (pkg_dir / "triage.assembly.yaml").write_text(ASSEMBLY_YAML)

    # the hand-built unit from tutorial step 1
    support = p.Unit("support", params=("tier", "question"), sections=(
        p.Static("greeting", "You are a support assistant."),
        p.Select("policy", on="tier", cases={
            "free": p.Static("free_policy", "Offer basic help."),
            "pro":  p.Static("pro_policy", "Offer priority help. Always mention escalation.",
                             tags=("escalation",)),
        }, default="free"),
        p.Static("task", "Answer this question: {{question}}"),
    ))

    pkg = load(pkg_dir)
    loaded = pkg.unit("support")  # the DECLARED name is the package address
    inputs = {"tier": "pro", "question": "x"}
    assert loaded.resolve(inputs).structure_hash == support.resolve(inputs).structure_hash

    # and the assembly resolves end to end, exactly as step 4 shows
    msgs = pkg["triage"].resolve(
        {"tier": "pro", "question": "How do I reset my password?"}
    ).materialize()
    assert [m.role for m in msgs] == ["system", "user"]


# --- links, reference sync ----------------------------------------------------

_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _prose_only(markdown: str) -> str:
    """Strip fenced blocks and inline code — syntax *examples* are not links."""
    no_fences = re.sub(r"```.*?```", "", markdown, flags=re.DOTALL)
    return re.sub(r"`[^`]*`", "", no_fences)


def _anchors(markdown: str) -> set[str]:
    """GitHub-style anchors for every heading (lowercase, punctuation dropped)."""
    out = set()
    for m in re.finditer(r"^#+\s+(.*)$", markdown, re.MULTILINE):
        text = re.sub(r"`([^`]*)`", r"\1", m.group(1))  # code spans keep their text
        slug = re.sub(r"[^\w\s-]", "", text.lower()).strip().replace(" ", "-")
        out.add(slug)
    return out


@pytest.mark.parametrize("doc", PUBLIC_DOCS, ids=lambda p: str(p.relative_to(REPO)))
def test_local_markdown_links_resolve(doc: Path) -> None:
    for target in _LINK_RE.findall(_prose_only(doc.read_text())):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        rel, _, anchor = target.partition("#")
        if rel:
            dest = doc.parent / rel
            assert dest.exists(), f"{doc.name}: broken link -> {target}"
        else:
            dest = doc
        if anchor and dest.suffix == ".md":
            assert anchor in _anchors(dest.read_text()), (
                f"{doc.name}: broken anchor -> {target}"
            )


def test_reference_docs_are_linked_from_the_index() -> None:
    index = (REPO / "docs" / "README.md").read_text()
    for ref in sorted((REPO / "docs" / "reference").glob("*.md")):
        assert f"reference/{ref.name}" in index, f"{ref.name} not linked from docs/README.md"


_ROW_RE = re.compile(r"^\| `(\w+)` \| `(peisinoe:E\.[\w.]+|E\.[\w.]+)` \|", re.MULTILINE)


def test_error_reference_matches_live_classes() -> None:
    """Every E-row in docs/reference/diagnostics.md must match the real class + code,
    and every coded public error class must have a row."""
    import peisinoe_core.errors as core_errors
    import peisinoe_tools.storage.errors as storage_errors

    def live_codes(mod: object) -> dict[str, str]:
        import inspect

        out: dict[str, str] = {}
        for name, cls in inspect.getmembers(mod, inspect.isclass):
            if cls.__module__ != mod.__name__ or not issubclass(cls, Exception):
                continue
            try:
                err = cls("x")
            except Exception:
                continue
            diag = getattr(err, "diagnostic", None)
            if diag is not None:
                out[name] = str(diag.code).removeprefix("peisinoe:")
        return out

    live = live_codes(core_errors) | live_codes(storage_errors)
    doc = (REPO / "docs" / "reference" / "diagnostics.md").read_text()
    documented = {name: code.removeprefix("peisinoe:") for name, code in _ROW_RE.findall(doc)}

    assert documented, "no rows parsed from diagnostics.md — table format changed?"
    for name, code in documented.items():
        assert name in live, f"diagnostics.md documents {name}, which does not exist"
        assert live[name] == code, f"{name}: doc says {code}, code says {live[name]}"
    missing = set(live) - set(documented)
    assert not missing, f"coded error classes missing from diagnostics.md: {sorted(missing)}"
