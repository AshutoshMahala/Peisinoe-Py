"""Compile a unit-bundle into a ``peisinoe_core.Unit``.

Three surface forms, one normal form (§15.2):

- **L1** — a bare ``.md`` file *is* a unit (name = file stem);
- **L2** — a folder whose body is ``index.md`` (name = folder name), for
  encapsulating an ``.md`` with its private ``assets/``;
- **L3** — a folder with ``unit.yaml`` (rung 5).

Precedence for a folder: ``unit.yaml`` > ``index.md`` > error. A content file
compiles to one ``Static`` of its parts (text + ``![](…)`` embeds); optional YAML
**front-matter** carries block metadata (``name``/``tags``/``raw``, §18.5). The
single section's name is the unit name (§18.6).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from peisinoe_core import Content, Input, Param, Static, Text, Unit
from peisinoe_core.templating import extract_placeholders, whole_placeholder

from .coerce import check_name
from .errors import BundleNotFound, ContentError, FileMissing
from .frontmatter import FrontMatter, parse_front_matter, split_front_matter
from .manifest import UnitResolver, load_manifest_unit
from .markdown import read_parts
from .parse import Parser, read_text_file


def load_unit(
    path: str | Path, *, parse: Parser | None = None, resolve_ref: UnitResolver | None = None
) -> Unit:
    """Load the unit-bundle at ``path`` into a ``Unit`` — **low-level primitive**.

    The intended entry point is ``load(folder)`` (rung 7), which resolves
    *assemblies and units by name* so callers never touch files directly (§19).
    ``load_unit`` loads a single unit *from a path*, for the loader's own tests and
    the trivial one-file case. ``parse`` is the bring-your-own parser, used only for
    a file that actually has front-matter (a plain ``.md`` stays parser-free).
    ``resolve_ref`` (supplied by a package) resolves ``child:`` unit references.
    """
    p = Path(path)
    if p.is_file():
        return _load_content_file(p, p.stem, parse)
    if p.is_dir():
        return _load_folder(p, parse, resolve_ref)
    raise FileMissing(f"path not found: {p}", path=str(p))


def _load_folder(p: Path, parse: Parser | None, resolve_ref: UnitResolver | None) -> Unit:
    """A folder unit: ``unit.yaml`` > ``index.md`` > error (§15.2 precedence)."""
    if (p / "unit.yaml").is_file():
        return load_manifest_unit(p, parse, resolve_ref)
    if (p / "index.md").is_file():
        return _load_content_file(p / "index.md", p.name, parse)
    raise BundleNotFound(f"{p.name!r} is not a unit (no unit.yaml or index.md)", path=str(p))


def _load_content_file(file: Path, default_name: str, parse: Parser | None) -> Unit:
    """Compile one content file (L1 bare ``.md`` or L2 ``index.md``) into a ``Unit``.

    Params: a front-matter ``params:`` block is the **complete declared signature**,
    and it **scopes substitution** — only declared names are holes; other ``{{…}}``
    tokens become literal (raw) chunks (``params: {}`` = fully literal file). Absent,
    params are inferred from ``{{…}}`` (all required str) — zero-config L1 unchanged.

    A param declared ``type: blob``/``ref`` is placed by a **standalone-line**
    ``{{token}}``, which compiles to an ``Input`` part (MultimodalInput §2); an
    inline occurrence of a binary param is a compile error (binary cannot splice
    into text — the loader knows the type and says so at the file).
    """
    front, body = split_front_matter(read_text_file(file))
    fm = parse_front_matter(front, parse) if front is not None else FrontMatter()
    binary = {n for n, t in (fm.param_types or {}).items() if t in ("blob", "ref")}
    if binary:
        parts = _compile_with_holes(body, binary, file)
    else:
        parts = read_parts(body, root=file.parent)
    name = check_name(fm.name or default_name, "unit name")
    section = Static(name, *parts, tags=fm.tags)
    params: Sequence[Param | str] = (
        fm.params if fm.params is not None else _inferred_params(parts)
    )
    return Unit(name, params=params, sections=(section,), markers=fm.markers)


#: Horizontal whitespace only — a hole-line test must never consume newlines.
_HSPACE = " \t\v\f"


def _compile_with_holes(body: str, binary: set[str], file: Path) -> tuple[Content, ...]:
    """Compile a body with declared binary params: holes first, embeds second.

    Hole recognition runs on the RAW body, so physical lines are still intact —
    an ``![embed](…)`` and a binary token sharing one line can never masquerade
    as a standalone hole (the raw segment keeps the token, and the inline scan
    below rejects it at the file). Embeds compile per text segment afterwards.
    """
    parts: list[Content] = []
    # the end-of-file newline strip applies ONCE to the whole body; segment
    # boundaries are interior, where trailing newlines are real content
    for seg in _split_hole_segments(body.rstrip("\n"), binary):
        if isinstance(seg, Input):
            parts.append(seg)
            continue
        inline = sorted(set(extract_placeholders(seg)) & binary)
        if inline:  # a binary token NOT alone on its line → invalid template
            raise ContentError(
                f"{file.name}: binary param {inline[0]!r} is embedded in text — "
                f"a blob/ref param is placed on a standalone line "
                f"({{{{{inline[0]}}}}} alone on its own line)",
                path=str(file),
                fields={"param": inline[0]},
            )
        parts.extend(read_parts(seg, root=file.parent, eof_strip=False))
    if not parts:
        # An empty body that merely DECLARES a binary param stays a valid unit
        # (declared-but-unplaced is check()-lint territory, never a load error).
        return read_parts(body, root=file.parent)
    return tuple(parts)


def _split_hole_segments(body: str, binary: set[str]) -> list[str | Input]:
    """Split the raw body at hole lines → text segments and ``Input`` parts.

    A *hole line* is a physical line whose content, after stripping horizontal
    whitespace, is exactly one placeholder (the core's ``whole_placeholder`` —
    the same grammar that makes a whole-string bind forward a binary intact)
    naming a ``blob``/``ref``-typed param. The hole line and its own newline are
    consumed; all other text — blank lines included — stays verbatim.
    """
    segs: list[str | Input] = []
    buf: list[str] = []

    def flush(*, terminated: bool) -> None:
        if not buf:
            return
        text = "\n".join(buf) + ("\n" if terminated else "")
        if text:
            segs.append(text)
        buf.clear()

    for line in body.split("\n"):
        hole = whole_placeholder(line.strip(_HSPACE))
        if hole is not None and hole in binary:
            flush(terminated=True)  # the pre-text keeps its final newline
            segs.append(Input(hole))
            continue
        buf.append(line)
    flush(terminated=False)  # end of body: no trailing separator to restore
    return segs


def _inferred_params(parts: tuple[Content, ...]) -> tuple[str, ...]:
    """Required params from ``{{placeholders}}`` in non-raw ``Text``, first-seen order."""
    seen: dict[str, None] = {}
    for part in parts:
        if isinstance(part, Text) and not part.raw:
            for name in extract_placeholders(part.text):
                seen.setdefault(name, None)
    return tuple(seen)
