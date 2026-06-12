"""Phase 0 / refactor — errors, enums, WDP codes."""

from __future__ import annotations

import pytest

from peisinoe_core import WDPCode, errors
from peisinoe_core.errors import (
    BuildError,
    Component,
    DuplicateSection,
    PeisinoeError,
    Primary,
    UnhashableContent,
)
from peisinoe_core.wdp import NAMESPACE, Diagnostic, Sequence, Severity


def test_wdp_code_of_normalizes_enums_and_int_sequence() -> None:
    code = WDPCode.of(Severity.ERROR, Component.BUILD, Primary.SECTION, Sequence.DUPLICATE)
    assert str(code) == "peisinoe:E.Build.Section.007"  # namespace is a prefix (WDP §3.1)
    assert code.is_blocking
    # project-specific int sequence is zero-padded to NNN
    assert str(WDPCode.of(Severity.ERROR, Component.BUILD, Primary.UNIT, 31)).endswith(".031")


def test_codes_built_from_enums_not_hardcoded_strings() -> None:
    # No error class hardcodes a code string; each declares enum parts.
    assert DuplicateSection.code is not None
    assert str(DuplicateSection.code) == "peisinoe:E.Build.Section.007"
    assert DuplicateSection.component is Component.BUILD
    assert DuplicateSection.primary is Primary.SECTION
    assert DuplicateSection.severity is Severity.ERROR


def test_every_concrete_error_has_a_unique_valid_code() -> None:
    seen: list[str] = []
    stack = [PeisinoeError]
    while stack:
        cls = stack.pop()
        stack.extend(cls.__subclasses__())
        if cls.code is not None:
            WDPCode.parse(str(cls.code))  # round-trips / valid
            seen.append(str(cls.code))
    assert len(seen) == len(set(seen)), "duplicate WDP codes"
    assert len(seen) >= 18


def test_message_has_code_path_and_specific_text() -> None:
    err = DuplicateSection("two sections named 'rules'", section_path="sys > rules")
    msg = str(err)
    assert "[peisinoe:E.Build.Section.007]" in msg
    assert "at sys > rules:" in msg
    assert "two sections named 'rules'" in msg
    assert err.section_path == "sys > rules"


def test_bare_error_falls_back_to_default_summary() -> None:
    # Even without a passed message, the error carries a specific summary.
    assert "Ref has no fingerprint" in str(UnhashableContent())
    assert "[peisinoe:E.Hash.Content.001]" in str(UnhashableContent())


def test_namespace_applied_centrally() -> None:
    # The namespace is defined once and shared by every code.
    assert NAMESPACE == "peisinoe"
    for cls in (DuplicateSection, UnhashableContent):
        assert cls.code is not None
        assert cls.code.namespace == NAMESPACE


def test_hierarchy() -> None:
    assert issubclass(DuplicateSection, BuildError)
    assert issubclass(BuildError, PeisinoeError)
    assert issubclass(UnhashableContent, PeisinoeError)


def test_sequence_semantics_match_spec() -> None:
    # Spot-check a few reserved sequence numbers from 6-SEQUENCE-CONVENTIONS.
    assert Sequence.MISSING == 1
    assert Sequence.DUPLICATE == 7
    assert Sequence.NOT_FOUND == 21
    assert Sequence.CORRUPTED == 25
    assert Sequence.UNAVAILABLE == 27


def test_catch_base() -> None:
    with pytest.raises(PeisinoeError):
        raise UnhashableContent("no fingerprint")
    with pytest.raises(errors.HashError):
        raise UnhashableContent("no fingerprint")


def test_diagnostic_supports_non_error_severities() -> None:
    # A warning is a Diagnostic value, never raised.
    warn = Diagnostic(
        WDPCode.of(Severity.WARNING, Component.HASH, Primary.CONTENT, Sequence.MISSING),
        "off-path Ref has no fingerprint",
    )
    assert warn.severity == "W"
    assert not warn.is_blocking
    assert str(warn) == "[peisinoe:W.Hash.Content.001] off-path Ref has no fingerprint"

    # Success / completed are diagnostics too.
    done = Diagnostic(
        WDPCode.of(Severity.COMPLETED, Component.MATERIALIZE, Primary.CONTENT, Sequence.COMPLETE),
        "all assets loaded",
    )
    assert done.severity == "K"
    assert not done.is_blocking
    assert str(done).startswith("[peisinoe:K.Materialize.Content.999]")


def test_error_embeds_a_blocking_diagnostic() -> None:
    err = UnhashableContent("no fingerprint", section_path="u > pic")
    assert err.diagnostic is not None
    assert err.diagnostic.is_blocking
    assert err.diagnostic.severity == "E"
    assert err.diagnostic.section_path == "u > pic"
    assert str(err) == str(err.diagnostic)


def test_error_can_carry_structured_fields() -> None:
    err = errors.FingerprintMismatch(
        "mismatch", fields={"expected": "a" * 8, "actual": "b" * 8}
    )
    assert err.diagnostic is not None
    assert err.diagnostic.fields["expected"] == "a" * 8
