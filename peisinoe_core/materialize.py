"""Materialization — load/defer content and render messages.

The only stage that may touch bytes. Walks the resolved tree, applies each
unit's ``joiner`` (dropping empty text), loads or defers
:class:`~peisinoe_core.content.Ref`\\ s per the loading policy, and emits
role-tagged :class:`Message`\\ s. Materialization **never changes any
hash** — identity is fixed at resolve time.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from .content import Blob, Ref, Segment, Text
from .errors import NotTextOnly
from .observe import ContentLoaded, Materialized, Observer
from .resolve import RBlob, ResolvedPrompt, RInput, RInputSeq, RNode, RRef, RText, RUnit
from .sources import ContentSource, FileSource

if TYPE_CHECKING:
    from .redaction import Redactor

_POLICIES = ("eager", "lazy", "hybrid")


class Deferred:
    """A not-yet-loaded :class:`~peisinoe_core.content.Ref`. ``load`` is idempotent."""

    def __init__(self, ref: Ref, sensitive: bool = False) -> None:
        self.ref = ref
        self.sensitive = sensitive
        self._blob: Blob | None = None

    @property
    def loaded(self) -> bool:
        return self._blob is not None

    def load(self, source: ContentSource) -> Blob:
        if self._blob is None:
            self._blob = Blob(self.ref.media_type, source.open(self.ref), sensitive=self.sensitive)
        return self._blob

    def get_raw(self) -> str:
        """A text-view descriptor — the bytes load via ``load``."""
        return f"<{self.ref.media_type}>"

    def get_safe(self, redactor: Redactor | None = None) -> str:
        """Masked descriptor for a text view: a redaction marker when sensitive."""
        if not self.sensitive:
            return f"<{self.ref.media_type}>"
        from .redaction import REDACT, RedactionContext

        r = redactor or REDACT
        return r(RedactionContext(value=self.ref, kind="ref", media_type=self.ref.media_type))

    def __repr__(self) -> str:
        uri = "<redacted>" if self.sensitive else repr(self.ref.uri)
        return f"Deferred(ref={uri}, loaded={self.loaded})"


Part = Text | Blob | Deferred


_EMPTY_MESSAGE_MARKERS: Mapping[str, str | int | bool] = MappingProxyType({})


@dataclass(frozen=True)
class Message:
    role: str | None
    parts: tuple[Part, ...]
    # opaque per-message markers from the MessageSpec (never hashed, never
    # interpreted by the core) — a metadata channel for BYO adapters/tooling
    markers: Mapping[str, str | int | bool] = _EMPTY_MESSAGE_MARKERS


class _Renderer:
    def __init__(self, policy: str, source: ContentSource, observer: Observer | None) -> None:
        self.policy = policy
        self.source = source
        self.observer = observer

    def _ref(self, ref: Ref, sensitive: bool, path: str) -> Part:
        if self.policy == "eager":
            blob = Blob(ref.media_type, self.source.open(ref), sensitive=sensitive)
            if self.observer is not None:
                self.observer.on_event(
                    ContentLoaded(
                        section_path=path,
                        media_type=ref.media_type,
                        byte_len=len(blob.data),
                    )
                )
            return blob
        # lazy and hybrid both defer in v0.1 (hybrid's size threshold is future work)
        return Deferred(ref, sensitive=sensitive)

    def node(self, node: RNode, path: str) -> list[Part]:
        if isinstance(node, RText):
            return [] if node.value == "" else [Text(node.value, segments=node.segments)]
        if isinstance(node, RBlob):
            blob = replace(node.blob, sensitive=True) if node.sensitive else node.blob
            return [blob]
        if isinstance(node, RRef):
            return [self._ref(node.ref, node.sensitive, path)]
        if isinstance(node, RInput):
            return self.node(node.node, path)
        if isinstance(node, RInputSeq):  # one hole → N parts, list order preserved
            parts: list[Part] = []
            for leaf in node.nodes:
                parts.extend(self.node(leaf, path))
            return parts
        # RUnit
        return self.unit(node, path)

    def unit(self, runit: RUnit, path: str) -> list[Part]:
        raw: list[Part] = []
        for child in runit.children:
            raw.extend(self.node(child, f"{path} > {runit.name}"))
        return _collapse(raw, runit.joiner)


def _collapse(parts: list[Part], joiner: str) -> list[Part]:
    """Merge runs of consecutive Text parts, concatenating their segments so
    per-value taint survives the merge; pass non-text parts through."""
    out: list[Part] = []
    buf: list[Text] = []

    def flush() -> None:
        if not buf:
            return
        segs: list[Segment] = []
        for i, t in enumerate(buf):
            if i:
                segs.append(Segment(joiner))
            segs.extend(t.segments if t.segments else (Segment(t.text),))
        out.append(Text("".join(s.text for s in segs), segments=tuple(segs)))
        buf.clear()

    for p in parts:
        if isinstance(p, Text):
            buf.append(p)
        else:
            flush()
            out.append(p)
    flush()
    return out


def materialize(
    resolved: ResolvedPrompt,
    *,
    policy: str = "eager",
    source: object | None = None,
    observer: Observer | None = None,
) -> tuple[Message, ...]:
    if policy not in _POLICIES:
        raise ValueError(f"policy must be one of {_POLICIES}, got {policy!r}")
    src: ContentSource = source if source is not None else FileSource()  # type: ignore[assignment]
    renderer = _Renderer(policy, src, observer)
    messages = tuple(
        Message(role, tuple(renderer.unit(root, role or "")), resolved.message_markers[i])
        for i, (role, root) in enumerate(resolved.messages)
    )
    if observer is not None:
        observer.on_event(
            Materialized(name=resolved.name, message_count=len(messages), policy=policy)
        )
    return messages


def materialize_text(resolved: ResolvedPrompt) -> str:
    """Join a text-only prompt to a string. Raises NotTextOnly otherwise.

    Uses the lazy policy so no bytes are loaded just to discover a prompt is
    not text-only.
    """
    chunks: list[str] = []
    for msg in materialize(resolved, policy="lazy"):
        for part in msg.parts:
            if not isinstance(part, Text):
                raise NotTextOnly(
                    f"prompt {resolved.name!r} contains non-text content; use materialize()"
                )
            chunks.append(part.text)
    return "\n\n".join(chunks)
