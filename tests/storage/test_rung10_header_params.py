"""Front-matter ``params:`` — a declared, complete signature for L1/L2 units.

Same schema as ``unit.yaml`` (mapping keyed by name; empty = required str;
``type``/``default``/``sensitive``). Declared ⇒ substitution is **scoped**: only
declared names are holes; any other ``{{…}}`` token is literal content (this
retires front-matter ``raw`` — ``params: {}`` = fully literal file). Absent ⇒
inference as before. Standalone-only: an ``include:``d file's header params are
ignored (it scopes against the including unit's signature).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import peisinoe_core as p
from peisinoe_tools.storage import load_unit
from peisinoe_tools.storage.errors import ManifestError
from tests.storage._harness import assert_same_unit

pytest.importorskip("yaml")


def test_declared_default_works_at_l1(tmp_path: Path) -> None:
    (tmp_path / "greet.md").write_text(
        "---\nparams:\n  name:\n  tier:\n    default: free\n---\n"
        "Hello {{name}}, welcome to the {{tier}} tier."
    )
    loaded = load_unit(tmp_path / "greet.md")
    built = p.Unit(
        "greet",
        params=(p.Param("name"), p.Param("tier", "free")),
        sections=(
            p.Static("greet", p.Text("Hello {{name}}, welcome to the {{tier}} tier.")),
        ),
    )
    assert_same_unit(loaded, built, {"name": "Ada"})
    assert loaded.required_inputs() == ["name"]  # tier has a default now — at L1
    text = loaded.resolve({"name": "Ada"}).materialize_text()
    assert text == "Hello Ada, welcome to the free tier."


def test_undeclared_token_is_literal_under_declared_signature(tmp_path: Path) -> None:
    # A declared signature SCOPES substitution: {{naem}} is not declared → it is
    # literal content (not a hole, not an error). The accepted trade for retiring
    # `raw`: a typo renders visibly instead of failing; a future check() may warn.
    (tmp_path / "u.md").write_text("---\nparams:\n  name:\n---\nHello {{naem}}, {{name}}.")
    loaded = load_unit(tmp_path / "u.md")
    assert loaded.required_inputs() == ["name"]  # naem did NOT become a param
    text = loaded.resolve({"name": "Ada"}).materialize_text()
    assert text == "Hello {{naem}}, Ada."  # literal token survives; real hole fills


def test_no_params_key_still_infers(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\ntags: [x]\n---\nHi {{who}}.")
    loaded = load_unit(tmp_path / "u.md")
    assert loaded.required_inputs() == ["who"]


def test_sensitive_flag_via_header(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text(
        "---\nparams:\n  email:\n    sensitive: true\n---\nContact {{email}}."
    )
    loaded = load_unit(tmp_path / "u.md")
    assert loaded.params[0].sensitive is True  # not hashed → checked directly


def test_norway_default_coerced(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text(
        '---\nparams:\n  mode:\n    default: "10"\n---\nMode {{mode}}.'
    )
    assert load_unit(tmp_path / "u.md").params[0].default == "10"


def test_bool_default_rejected(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\nparams:\n  flag:\n    default: on\n---\nX {{flag}}.")
    with pytest.raises(ManifestError):
        load_unit(tmp_path / "u.md")


def test_params_must_be_a_mapping(tmp_path: Path) -> None:
    (tmp_path / "u.md").write_text("---\nparams: [name, tier]\n---\nHi {{name}}.")
    with pytest.raises(ManifestError):
        load_unit(tmp_path / "u.md")


def test_included_files_header_params_are_ignored(tmp_path: Path) -> None:
    # The included file declares a default for `who`; the including unit does NOT.
    # The unit.yaml signature owns the include → `who` stays required.
    (tmp_path / "body.md").write_text(
        "---\nparams:\n  who:\n    default: World\n---\nHi {{who}}."
    )
    (tmp_path / "unit.yaml").write_text(
        "params:\n  who:\nsections:\n  - name: s\n    include: body.md\n"
    )
    loaded = load_unit(tmp_path)
    assert loaded.required_inputs() == ["who"]  # no default leaked from the include
