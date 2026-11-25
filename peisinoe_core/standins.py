"""Stand-ins — let a model work with values it never sees.

A :class:`StandIns` table gives each sensitive value a token.
:meth:`~StandIns.hide` puts tokens in messages where they are marked sensitive
(see :mod:`peisinoe_core.redaction`), the model uses the tokens as it would the
values, and :meth:`~StandIns.restore` puts values back in a tool call's
arguments, just before the call runs.

This is a step over *materialized* messages. Nothing here is hashed, so a
prompt has one identity, hidden or not. *Detecting* what is sensitive, and
deciding what may be restored, stay with the consumer.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import replace
from itertools import groupby

from .content import Text
from .errors import NoStandIn
from .materialize import Message, Part

_PREFIX_RE = re.compile(r"[A-Za-z0-9_-]+")


class StandIns:
    """Stand-ins for sensitive values, for as long as a conversation lasts.

    Keep one table for a whole conversation, so that a value has the same token
    in every turn. The table holds the real values: treat it with the same
    confidentiality as they need. It is not thread-safe.

    ``prefix`` is in every token: ``[prefix-1]``, ``[prefix-2]``, and so on. It
    is ASCII letters, digits, ``-`` and ``_``. Make it random, for example
    ``"secret-" + secrets.token_hex(4)``, so that no text written beforehand can
    name a token.

    A value shorter than ``min_length`` characters is hidden where it is
    marked, but not looked for anywhere else, where it would match by chance.
    """

    def __init__(self, prefix: str, *, min_length: int = 8) -> None:
        if _PREFIX_RE.fullmatch(prefix) is None:
            raise ValueError("a prefix is one or more ASCII letters, digits, '-' and '_'")
        self.prefix = prefix
        self.min_length = min_length
        # No more digits than a table can need: a long number is just text.
        self._token_re = re.compile(rf"\[{re.escape(prefix)}-([1-9][0-9]{{0,8}})\]")
        self._values: list[str] = []  # the value of token n is at n - 1
        self._numbers: dict[str, int] = {}
        self._known: dict[str, None] = {}  # what ``find`` looks for, as an ordered set

    # --- learning and finding -------------------------------------------------

    def learn(self, value: str) -> None:
        """Make :meth:`find` and :meth:`hide` look for ``value``.

        For a secret the consumer knows by other means (an environment file).
        """
        if value and len(value) >= self.min_length:
            self._known[value] = None

    def learn_marked(self, messages: Iterable[Message]) -> None:
        """Learn every value that is marked sensitive in ``messages``.

        :meth:`hide` does this. Call it to mask without hiding.

        Literal text that is marked along with values (a sensitive param bound
        to ``"{{a}}: {{b}}"``) is not learned: it would turn up by chance.
        """
        for message in messages:
            for part in message.parts:
                if not isinstance(part, Text):
                    continue
                segments = (s for s in part.segments or () if s.sensitive or s.text)
                for sensitive, run in groupby(segments, key=lambda s: s.sensitive):
                    if sensitive:
                        marked = list(run)
                        for s in [s for s in marked if s.param is not None] or marked:
                            self.learn(s.text)

    def find(self, text: str) -> tuple[tuple[int, int], ...]:
        """Where ``text`` holds learned values, in order.

        For text that is not from a template, such as a tool's result: the
        spans fit ``sensitive(text, spans=...)``. Only exact copies are found,
        not encoded ones. Copies that overlap are one span.
        """
        found: list[tuple[int, int]] = []
        for value in self._known:
            at = text.find(value)
            while at != -1:
                found.append((at, at + len(value)))
                at = text.find(value, at + 1)
        return _merged(found)

    # --- hiding ---------------------------------------------------------------

    def hide(self, messages: Iterable[Message]) -> tuple[Message, ...]:
        """``messages`` with a token in place of each sensitive stretch of text.

        That is each marked value, and each copy of a learned value, marked or
        not. Those that overlap are one stretch. Marked literal text has a token
        too. Text that has tokens in it holds no value any more, so it is not
        marked.

        A sensitive part that is not text has no stand-in: :class:`NoStandIn`
        is raised, and nothing is learned.
        """
        messages = tuple(messages)
        for i, message in enumerate(messages):
            for j, part in enumerate(message.parts):
                if not isinstance(part, Text) and part.sensitive:
                    raise NoStandIn(
                        f"message {i}, part {j} is sensitive and not text; leave it out"
                    )
        self.learn_marked(messages)
        return tuple(
            replace(message, parts=tuple(self._hide_part(part) for part in message.parts))
            for message in messages
        )

    def _hide_part(self, part: Part) -> Part:
        if not isinstance(part, Text):
            return part
        text, marks = _marked(part)
        stretches = _merged([*marks, *self.find(text)])
        if not stretches:
            return part
        out: list[str] = []
        pos = 0
        for start, end in stretches:
            out += (text[pos:start], self._token(text[start:end]))
            pos = end
        out.append(text[pos:])
        return Text("".join(out), raw=part.raw)

    def _token(self, value: str) -> str:
        number = self._numbers.get(value)
        if number is None:
            self._values.append(value)
            number = self._numbers[value] = len(self._values)
        return f"[{self.prefix}-{number}]"

    # --- restoring ------------------------------------------------------------

    def value(self, token: str) -> str | None:
        """The value a token stands for, or ``None``."""
        match = self._token_re.fullmatch(token)
        return None if match is None else self._value(match)

    def uses(self, arguments: object) -> tuple[str, ...]:
        """The tokens in ``arguments``, each once, in order of first use.

        These are what :meth:`restore` can put back. Check them first: a page
        the model read can tell it to send a token somewhere.
        """
        tokens: dict[str, None] = {}
        for text in _strings(arguments):
            for match in self._token_re.finditer(text):
                if self._value(match) is not None:
                    tokens[match.group()] = None
        return tuple(tokens)

    def restore(self, arguments: object, allow: Collection[str]) -> object:
        """A copy of ``arguments`` with the values of the ``allow``-ed tokens.

        ``arguments`` is parsed JSON. Do not pass JSON *text*: a value with a
        quote in it would change what the text means. Object keys stay as they
        are, and so does any other token.

        Run what this returns, and keep what the model wrote in the
        conversation.
        """
        allowed = frozenset((allow,) if isinstance(allow, str) else allow)

        def put_back(match: re.Match[str]) -> str:
            value = self._value(match) if match.group() in allowed else None
            return match.group() if value is None else value

        todo: list[dict[object, object] | list[object]] = []

        def copy(item: object) -> object:
            if isinstance(item, str):
                return self._token_re.sub(put_back, item)
            new: dict[object, object] | list[object]
            if isinstance(item, Mapping):
                new = dict(item)
            elif isinstance(item, (list, tuple)):
                new = list(item)
            else:
                return item
            todo.append(new)  # its items are copied later
            return new

        out = copy(arguments)
        while todo:  # not recursive: the model decides how deep this is
            box = todo.pop()
            if isinstance(box, dict):
                for key, item in box.items():
                    box[key] = copy(item)
            else:
                box[:] = [copy(item) for item in box]
        return out

    def _value(self, match: re.Match[str]) -> str | None:
        number = int(match.group(1))
        return self._values[number - 1] if number <= len(self._values) else None


def _marked(part: Text) -> tuple[str, list[tuple[int, int]]]:
    """A part's text, and where each marked segment of it is."""
    if not part.segments:
        return part.text, []
    marks: list[tuple[int, int]] = []
    pos = 0
    for segment in part.segments:
        end = pos + len(segment.text)
        if segment.sensitive and pos < end:
            marks.append((pos, end))
        pos = end
    return "".join(s.text for s in part.segments), marks


def _merged(spans: list[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """Sorted, with spans that overlap made one. Spans that touch stay apart."""
    out: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
        else:
            out.append((start, end))
    return tuple(out)


def _strings(value: object) -> Iterator[str]:
    """Every string value in parsed JSON, in order. Keys are not values."""
    stack: list[Iterator[object]] = [iter((value,))]
    while stack:  # not recursive: the model decides how deep this is
        for item in stack[-1]:
            if isinstance(item, str):
                yield item
            elif isinstance(item, Mapping):
                stack.append(iter(item.values()))
                break
            elif isinstance(item, (list, tuple)):
                stack.append(iter(item))
                break
        else:
            stack.pop()
