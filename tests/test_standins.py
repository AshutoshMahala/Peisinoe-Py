"""Stand-ins: hiding sensitive text from a model, finding copies of it, and
putting values back in a tool call's arguments."""

from __future__ import annotations

import json
import secrets
from types import MappingProxyType

import pytest

import peisinoe_core as p
from peisinoe_core.content import Segment

KEY = "sk-12345678"


def _table(min_length: int = 8) -> p.StandIns:
    return p.StandIns("hid", min_length=min_length)


def _note() -> p.Unit:
    return p.Unit("U", params=("note",), sections=(p.Static("s", p.Text("Note: {{note}}.")),))


def _messages(note: object) -> tuple[p.Message, ...]:
    return _note().resolve({"note": note}).materialize()  # type: ignore[dict-item]


def _said(*parts: p.Part | str) -> p.Message:
    """A message that is not from a template."""
    return p.Message("user", tuple(p.Text(x) if isinstance(x, str) else x for x in parts))


def _texts(messages: tuple[p.Message, ...]) -> list[str]:
    return [part.text for m in messages for part in m.parts if isinstance(part, p.Text)]


def _hide(table: p.StandIns, *messages: p.Message) -> list[str]:
    return _texts(table.hide(messages))


# --- hiding ------------------------------------------------------------------


def test_hide_puts_a_token_where_text_is_marked() -> None:
    table = _table()
    note = p.sensitive(f"my key is {KEY}, thanks", spans=[(10, 21)])
    hidden = table.hide(_messages(note))
    assert _texts(hidden) == ["Note: my key is [hid-1], thanks."]
    assert table.value("[hid-1]") == KEY
    # it holds no value any more, so there is nothing to mask
    part = hidden[0].parts[0]
    assert isinstance(part, p.Text)
    assert part.segments is None
    assert part.get_safe() == part.get_raw() == part.text


def test_a_value_keeps_its_token() -> None:
    table = _table()
    assert _texts(table.hide(_messages(p.sensitive("ada")))) == ["Note: [hid-1]."]
    assert _texts(table.hide(_messages(p.sensitive("bob")))) == ["Note: [hid-2]."]
    assert _texts(table.hide(_messages(p.sensitive("ada")))) == ["Note: [hid-1]."]
    # and hidden text is left as it is
    again = table.hide(table.hide(_messages(p.sensitive("ada"))))
    assert _texts(again) == ["Note: [hid-1]."]


def test_tokens_are_numbered_as_they_appear() -> None:
    table = _table()
    note = p.sensitive("ab cd ab ef", spans=[(9, 11), (6, 8), (3, 5), (0, 2)])
    assert _texts(table.hide(_messages(note))) == ["Note: [hid-1] [hid-2] [hid-1] [hid-3]."]
    assert [table.value(f"[hid-{n}]") for n in (1, 2, 3, 4)] == ["ab", "cd", "ef", None]


def test_numbers_of_several_digits() -> None:
    table = _table()
    for n in range(1, 121):
        assert _texts(table.hide(_messages(p.sensitive(f"s{n}")))) == [f"Note: [hid-{n}]."]
    arguments = "[hid-1][hid-12][hid-120][hid-121]"
    assert table.uses(arguments) == ("[hid-1]", "[hid-12]", "[hid-120]")
    assert table.restore(arguments, ["[hid-12]", "[hid-120]"]) == "[hid-1]s12s120[hid-121]"
    assert table.value("[hid-10]") == "s10"


def _bound(bind: str, **inputs: str) -> tuple[p.Message, ...]:
    """A value bound to a child's sensitive param, which marks all of it."""
    child = p.Unit(
        "C", params=(p.Param("v", sensitive=True),), sections=(p.Static("s", "<{{v}}>"),)
    )
    parent = p.Unit(
        "P", params=tuple(inputs), sections=(p.Child("c", child, bind={"v": bind}),)
    )
    return parent.resolve(inputs).materialize()


def test_each_value_has_its_own_token() -> None:
    # the literal text between two values is marked too, and has one of its own
    table = _table()
    login = _bound("{{a}}: {{b}}", a="ada", b="correct horse")
    assert _texts(table.hide(login)) == ["<[hid-1][hid-2][hid-3]>"]
    assert [table.value(f"[hid-{n}]") for n in (1, 2, 3)] == ["ada", ": ", "correct horse"]
    # so a value has one token, however it is marked, and where it is not
    assert _hide(table, _said("the password is correct horse")) == ["the password is [hid-3]"]
    assert _texts(table.hide(_messages(p.sensitive("correct horse")))) == ["Note: [hid-3]."]
    # nothing is between two values that touch
    pair = p.Unit("U", params=(p.Param("a", sensitive=True), p.Param("b", sensitive=True)),
                  sections=(p.Static("s", "{{a}}{{b}}"),))
    messages = pair.resolve({"a": "ada", "b": "correct horse"}).materialize()
    assert _texts(table.hide(messages)) == ["[hid-1][hid-3]"]
    # and it makes no difference if the marks come from ``find``
    table.learn(KEY)
    twice = KEY + KEY
    assert _hide(table, _said(twice)) == ["[hid-4][hid-4]"]
    again = _messages(p.sensitive(twice, spans=table.find(twice)))
    assert _texts(table.hide(again)) == ["Note: [hid-4][hid-4]."]


def test_literal_text_among_values_is_not_learned() -> None:
    table = _table()
    table.learn_marked(_bound("a long literal {{a}}", a="correct horse"))
    assert table.find("a long literal x") == ()
    assert table.find("a long literal correct horse") == ((15, 28),)
    # not even when the value is empty
    table.learn_marked(_bound("another long literal {{a}}", a=""))
    assert table.find("another long literal ") == ()
    parts = (Segment("long literal", True), Segment(""), Segment("correct horse", True, "p"))
    apart = _table()
    apart.learn_marked([_said(p.Text("", segments=parts))])
    assert apart.find("long literal correct horse") == ((13, 26),)


def test_a_mark_that_holds_no_value_of_a_param_is_learned() -> None:
    # a constant bind, and text that is not from a template
    table = _table()
    table.learn_marked(_bound("constant secret"))
    assert table.find("a constant secret") == ((2, 17),)
    parts = (Segment("marked by hand", True), Segment("-"), Segment("correct horse", True, "p"))
    table.learn_marked([_said(p.Text("", segments=parts))])
    assert table.find("marked by hand-correct horse") == ((0, 14), (15, 28))
    # a value in another mark does not count, and nor does one that is not marked
    other = (Segment("correct horse", True, "p"), Segment("-"),
             Segment("marked later", True), Segment("", False, "q"))
    table.learn_marked([_said(p.Text("", segments=other))])
    assert table.find("marked later") == ((0, 12),)


def test_an_empty_value_needs_no_token() -> None:
    table = _table()
    assert _texts(table.hide(_messages(p.sensitive("")))) == ["Note: ."]
    assert table.value("[hid-1]") is None
    empty = p.Text("ab", segments=(Segment("a", True), Segment("", True), Segment("b")))
    assert _hide(table, _said(empty)) == ["[hid-1]b"]
    gap = p.Text("ab", segments=(Segment("a", True), Segment(""), Segment("b", True)))
    assert _hide(table, _said(gap)) == ["[hid-1][hid-2]"]


def test_everything_else_in_a_message_is_kept() -> None:
    unit = p.Unit("U", params=("note",), sections=(p.Static("s", "{{note}}", p.Input("note")),))
    asm = p.Assembly("A", messages=(
        p.MessageSpec("system", unit, {"note": "hi"}, markers={"cache": "breakpoint"}),
        p.MessageSpec("user", unit, {"note": "{{note}}"}),
    ))
    messages = asm.resolve({"note": p.sensitive("ada")}).materialize()
    hidden = _table().hide(messages)
    assert [m.role for m in hidden] == ["system", "user"]
    assert dict(hidden[0].markers) == {"cache": "breakpoint"}
    assert hidden[0].parts == messages[0].parts
    assert _texts(hidden) == ["hi\n\nhi", "[hid-1]\n\n[hid-1]"]
    image = p.Blob("image/png", b"x")
    later = p.Deferred(p.Ref("image/png", "u"))
    parts = _table().hide([_said("a", image, later)])[0].parts
    assert parts[1] is image and parts[2] is later
    raw = p.Text("ada", raw=True, segments=(Segment("ada", True),))
    part = _table().hide([_said(raw)])[0].parts[0]
    assert isinstance(part, p.Text) and part.raw


def test_a_hidden_prompt_has_the_same_identity() -> None:
    resolved = _note().resolve({"note": p.sensitive(KEY)})
    before = (resolved.structure_hash, resolved.instance_hash)
    _table().hide(resolved.materialize())
    assert (resolved.structure_hash, resolved.instance_hash) == before
    assert resolved.materialize_text() == f"Note: {KEY}."


@pytest.mark.parametrize(
    "part",
    [
        p.Blob("image/png", b"x", sensitive=True),
        p.Deferred(p.Ref("image/png", "u"), sensitive=True),
    ],
)
def test_only_text_has_a_stand_in(part: p.Part) -> None:
    table = _table()
    marked = _messages(p.sensitive(KEY))
    with pytest.raises(p.errors.NoStandIn, match="message 1, part 2 is sensitive") as ei:
        table.hide([*marked, _said("a", p.Blob("image/png", b"y"), part)])
    assert str(ei.value.code) == "peisinoe:E.Materialize.StandIn.009"
    assert table.find(KEY) == ()  # nothing is learned from messages that are refused


# --- copies of a learned value -----------------------------------------------


def test_copies_are_hidden_wherever_they_are() -> None:
    table = _table()
    copies = (_said(f"old {KEY}"), *_messages(p.sensitive(KEY)), _said(f"{KEY}{KEY}!"))
    assert _hide(table, *copies) == ["old [hid-1]", "Note: [hid-1].", "[hid-1][hid-1]!"]
    # in later turns too
    assert _hide(table, _said(f"env: {KEY}")) == ["env: [hid-1]"]
    # and if the mark is after a picture
    marked = p.Text("another secret", segments=(Segment("another secret", True),))
    turn = (_said(p.Blob("image/png", b"x"), marked), _said("another secret"))
    assert _hide(table, *turn) == ["[hid-2]", "[hid-2]"]


def test_a_copy_across_unmarked_segments_is_hidden() -> None:
    unit = p.Unit("U", params=("end",), sections=(p.Static("s", "sk-{{end}}"),))
    table = _table()
    table.learn(KEY)
    assert _texts(table.hide(unit.resolve({"end": "12345678"}).materialize())) == ["[hid-1]"]


def test_a_copy_and_a_mark_that_overlap_are_one_stretch() -> None:
    table = _table()
    table.learn("ABCDEFGHIJ")
    part = p.Text("xABCDEFGHIJKy", segments=(
        Segment("xABCDEFGHI"), Segment("JK", True), Segment("y")))
    assert _hide(table, _said(part)) == ["x[hid-1]y"]
    assert table.value("[hid-1]") == "ABCDEFGHIJK"
    # a copy inside a mark is part of it, and one beside a mark is not
    inside = p.Text("<ABCDEFGHIJ>", segments=(Segment("<ABCDEFGHIJ>", True),))
    assert _hide(table, _said(inside)) == ["[hid-2]"]
    beside = p.Text("zABCDEFGHIJ", segments=(Segment("z", True), Segment("ABCDEFGHIJ")))
    assert _hide(table, _said(beside)) == ["[hid-3][hid-4]"]
    # one copy can be over several marks
    over = p.Text("", segments=(Segment("ABC", True), Segment("DEF", True), Segment("GHIJ", True)))
    assert _hide(table, _said(over)) == ["[hid-4]"]


def test_find() -> None:
    table = _table()
    assert table.find(KEY) == ()
    table.learn(KEY)
    table.learn("correct horse")
    table.learn(KEY)
    assert table.find("") == ()
    assert table.find(f"{KEY} correct horse {KEY}") == ((0, 11), (12, 25), (26, 37))
    assert table.find(f"{KEY}{KEY}") == ((0, 11), (11, 22))  # touching copies stay apart
    assert table.find(KEY.upper()) == ()
    assert table.find(KEY[:-1]) == ()


def test_find_joins_copies_that_overlap() -> None:
    table = _table()
    table.learn("abcdefgh")
    table.learn("efghijkl")
    assert table.find("abcdefghijkl") == ((0, 12),)
    table.learn("aaaaaaaa")
    assert table.find("-" + "a" * 11 + "-") == ((1, 12),)
    table.learn("bcdefghi")
    assert table.find("abcdefghi") == ((0, 9),)
    table.learn("ijklmnop-ijklmnop")
    table.learn("lmnop-ij")
    assert table.find("ijklmnop-ijklmnop") == ((0, 17),)


def test_find_fits_sensitive() -> None:
    table = _table()
    table.learn(KEY)
    result = f"é😀 {KEY} ok"
    part = _messages(p.sensitive(result, spans=table.find(result)))[0].parts[0]
    assert isinstance(part, p.Text)
    assert part.get_safe() == "Note: é😀 [REDACTED] ok."


def test_short_values_are_not_looked_for() -> None:
    table = _table()
    note = p.sensitive("ada 1234567 12345678", spans=[(0, 3), (4, 11), (12, 20)])
    assert _texts(table.hide(_messages(note))) == ["Note: [hid-1] [hid-2] [hid-3]."]
    assert table.find("ada 1234567 12345678") == ((12, 20),)
    # length counts characters, and can be chosen
    short = _table(min_length=3)
    short.learn("éé")
    short.learn("ééé")
    assert short.find("éé") == () and short.find("éééé") == ((0, 4),)
    usual = p.StandIns("hid")
    usual.learn("1234567")
    usual.learn("abcdefgh")
    assert usual.find("1234567 abcdefgh") == ((8, 16),)
    none = _table(min_length=0)
    none.learn("")
    none.learn("x")
    assert none.find("axa") == ((1, 2),)


def test_learning_without_hiding() -> None:
    table = _table()
    table.learn_marked([*_messages(p.sensitive(KEY)), _said(p.Blob("i/p", b"x", sensitive=True))])
    assert table.find(KEY) == ((0, 11),)
    assert table.value("[hid-1]") is None  # no token was needed yet


# --- putting values back -----------------------------------------------------


def _used() -> p.StandIns:
    """1 is the key, 2 is ``correct "horse"``."""
    table = _table()
    table.hide([_said(
        p.Text("", segments=(Segment(KEY, True), Segment(" "), Segment('correct "horse"', True)))
    )])
    return table


def test_uses_lists_what_restore_would_put_back() -> None:
    table = _used()
    arguments = {
        "b": ["[hid-2]", {"z": "x[hid-1]y[hid-2]"}],
        "a": "[hid-1]",
        "[hid-1]": 5,
        "n": None,
        "t": True,
        "f": 1.5,
    }
    assert table.uses(arguments) == ("[hid-2]", "[hid-1]")
    assert table.uses({"[hid-1]": 1}) == ()  # a key is not a value
    assert table.uses("as [hid-1]") == ("[hid-1]",)
    assert table.uses(["[hid-3]", "[HID-1]", 5, None]) == ()
    assert table.uses(MappingProxyType({"a": ("[hid-1]", "[hid-2]")})) == ("[hid-1]", "[hid-2]")


def test_restore_puts_back_what_is_allowed() -> None:
    table = _used()
    arguments = {"a": "[hid-1]-[hid-2]", "l": ["[hid-1]", [{"k": ("[hid-2]", 7)}]], "[hid-1]": None}
    before = json.dumps(arguments)
    assert table.restore(arguments, table.uses(arguments)) == {
        "a": KEY + '-correct "horse"',
        "l": [KEY, [{"k": ['correct "horse"', 7]}]],
        "[hid-1]": None,
    }
    assert table.restore(arguments, ["[hid-1]"])["a"] == KEY + "-[hid-2]"  # type: ignore[index]
    assert table.restore(arguments, []) == json.loads(before)
    assert json.dumps(arguments) == before  # the model's own words are kept
    assert table.restore("[hid-1][hid-2]", "[hid-2]") == '[hid-1]correct "horse"'
    frozen = MappingProxyType({"a": "[hid-1]"})
    assert table.restore([frozen], ["[hid-1]"]) == [{"a": KEY}]
    assert table.restore(5, ["[hid-1]"]) == 5
    assert table.restore(None, ["[hid-1]"]) is None


def test_restore_does_not_look_at_what_it_put_back() -> None:
    table = _table()
    sneaky = p.Text("", segments=(Segment(KEY, True), Segment(" "), Segment("<[hid-1]>", True)))
    table.hide([_said(sneaky)])
    assert table.restore("[hid-2]", ["[hid-1]", "[hid-2]"]) == "<[hid-1]>"


def test_hide_and_restore_are_opposites() -> None:
    table = _table()
    text = f"a {KEY} b correct horse{KEY}"
    table.learn(KEY)
    table.learn("correct horse")
    hidden = _hide(table, _said(text))[0]
    assert hidden == "a [hid-1] b [hid-2][hid-1]"
    assert table.restore(hidden, table.uses(hidden)) == text


@pytest.mark.parametrize(
    "text",
    [
        "[hid-0]", "[hid-01]", "[hid-]", "[hid-1", "hid-1]", "[hid1]", "[hid--1]", "[hid-1 ]",
        "[ hid-1]", "[hid-3]", "[hid-x1]", "[hid-1x]", "[HID-1]", "[hid-+1]", "[hid-1_0]",
        "[hid-١]", "[hid-999999999]", "[hid-" + "1" * 5000 + "]", "[xhid-1]", "[hid\n-1]",
    ],
)
def test_what_is_not_a_token(text: str) -> None:
    table = _used()
    assert table.uses(text) == ()
    assert table.restore(text, [text, "[hid-1]", "[hid-2]"]) == text
    assert table.value(text) is None


def test_tokens_are_found_in_any_text() -> None:
    table = _used()
    for text, expected in [
        ("[[hid-1]]", f"[{KEY}]"),
        ("[hid-[hid-1]", f"[hid-{KEY}"),
        ("[hid-1][hid-1]", KEY + KEY),
        ("[hid-1]1]", KEY + "1]"),
        ("[hid-0][hid-1]", "[hid-0]" + KEY),
    ]:
        assert table.uses(text) == ("[hid-1]",)
        assert table.restore(text, ["[hid-1]"]) == expected
    assert table.value("[hid-1] ") is None
    assert table.value("x[hid-1]") is None


def test_a_number_ends_at_the_bracket() -> None:
    table = _table()
    table.hide([_said(p.Text("", segments=(Segment("ada", True), Segment("2024"))))])
    hidden = _hide(table, _said(p.Text("", segments=(Segment("ada", True), Segment("2024")))))[0]
    assert hidden == "[hid-1]2024"
    assert table.restore(hidden, ["[hid-1]"]) == "ada2024"


def test_arguments_can_be_deep() -> None:
    table = _used()
    deep: object = "[hid-1]"
    for _ in range(50_000):
        deep = [deep]
    assert table.uses(deep) == ("[hid-1]",)
    out = table.restore(deep, ["[hid-1]"])
    while isinstance(out, list):
        out = out[0]
    assert out == KEY
    while isinstance(deep, list):  # taken apart, so that it can be freed without recursion
        deep = deep[0]


# --- the table ---------------------------------------------------------------


@pytest.mark.parametrize("prefix", ["", "a b", "a]", "[a", "é", "a.b", "a\n", "{{x}}"])
def test_bad_prefix(prefix: str) -> None:
    with pytest.raises(ValueError, match="prefix"):
        p.StandIns(prefix)


def test_prefix_is_plain_text() -> None:
    table = p.StandIns("A_b-9-")
    assert _hide(table, _said(p.Text("", segments=(Segment("ada", True),)))) == ["[A_b-9--1]"]
    assert table.value("[A_b-9--1]") == "ada"
    assert table.value("[Axb-9--1]") is None
    assert table.value("[A_b.9--1]") is None
    random = p.StandIns("secret-" + secrets.token_hex(4))
    assert random.value("[secret-1]") is None


def test_tables_are_apart() -> None:
    one, two = _used(), p.StandIns("two")
    assert two.uses("[hid-1]") == ()
    assert two.restore("[hid-1]", ["[hid-1]"]) == "[hid-1]"
    assert one.find(KEY) and not two.find(KEY)


def test_repr_does_not_leak() -> None:
    assert KEY not in repr(_used())
