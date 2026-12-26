# SPDX-License-Identifier: Apache-2.0
"""The variants ``AbiLean.ApiBasis.Names`` computes, compiled and run.

``variants`` in ``formal/lean/AbiLean/ApiBasis/Names.lean`` lists edits whose
outcome a smaller model gets wrong. Lean computes each outcome from the
declarations; here the compiler shows it for the same declarations.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_api_names_integration import (
    Case,
    Side,
    _build,
    _outcome,
    pytestmark as pytestmark,
)

_LEAN = Path(__file__).parents[1] / "formal/lean/AbiLean/ApiBasis/Names.lean"

_TAG = '__attribute__((abi_tag("v2"))) '
_PLAIN = "struct P { int v; };"


def _tagged(tag: str) -> Side:
    return Side(
        f"struct {tag}T {{ int v; int get() const; }}; T make();",
        "int T::get() const { return v; } T make() { return T{2}; }",
    )


def _tailed(ctor: str) -> Side:
    return Side(
        f"struct H {{ {ctor}int id; char k; }}; struct F : H {{ char flag; }}; "
        "int read(const F &);",
        "int read(const F &f) { return f.flag; }",
    )


def _holding(inner: str) -> Side:
    return Side(
        "struct I { int a; }; struct J { int a, b; }; "
        f"struct O {{ int x; {inner} i; int z; }}; int read(const O &);",
        "int read(const O &o) { return o.z; }",
    )


def _offering(kept: str, body: str, inside: str, after: str = "") -> tuple[Side, Side]:
    """``n::v1`` inline, and the same namespace named by a using-directive."""
    text = f"namespace n {{ {kept} %s {{ {inside} }} {after} %s }}"
    return (
        Side(text % ("inline namespace v1", ""), body),
        Side(text % ("namespace v1", "using namespace v1;"), body),
    )


VARIANTS: dict[str, Case] = {
    "method_of_a_tagged_class": Case(
        _tagged(""), _tagged(_TAG), "", "[] { T t = {1}; return t.get(); }()"
    ),
    "function_returning_a_tagged_class": Case(
        _tagged(""), _tagged(_TAG), "", "make().v"
    ),
    "tagged_function": Case(
        Side("int g();", "int g() { return 1; }"),
        Side(f"{_TAG}int g();", "int g() { return 1; }"),
        "",
        "g()",
    ),
    "base_gained_a_constructor": Case(
        _tailed(""), _tailed("H() {} "), "", "[] { F f; f.flag = 7; return read(f); }()"
    ),
    "member_class_grew": Case(
        _holding("I"), _holding("J"), "", "[] { O o; o.z = 7; return read(o); }()"
    ),
    "aggregate_member_became_private": Case(
        Side(_PLAIN), Side("struct P { private: int v; };"), "", "(P{1}, 1)"
    ),
    "aggregate_gained_a_constructor": Case(
        Side(_PLAIN), Side("struct P { P() {} int v; };"), "", "P{1}.v"
    ),
    "class_in_two_inline_namespaces": Case(
        Side("namespace n { inline namespace a { struct S { int v; }; } }"),
        Side(
            "namespace n { inline namespace a { struct S { int v; }; } "
            "inline namespace b { struct S { int v; }; } }"
        ),
        "",
        "n::S{1}.v",
    ),
    "base_became_abstract": Case(
        Side("struct B { virtual int w() { return 1; } }; struct D : B {};"),
        Side("struct B { virtual int w() = 0; }; struct D : B {};"),
        "",
        "(D(), 1)",
    ),
    "directive_brings_no_argument_lookup": Case(
        *_offering(
            "struct S { int v; };", "", "inline int h(const S &s) { return s.v; }"
        ),
        "",
        "h(n::S{1})",
    ),
    "directive_shadowed_by_an_overload": Case(
        *_offering(
            "",
            "int n::v1::f(int) { return 1; } int n::f(const char *) { return 2; }",
            "int f(int);",
            "int f(const char *);",
        ),
        "",
        "n::f(3)",
    ),
}


def _computed() -> dict[str, str]:
    """``{variant: outcome}``, proved by ``variants_as_compiled``."""
    text = _LEAN.read_text(encoding="utf-8")
    body = text[
        text.index("def variants :") : text.index("theorem variants_as_compiled")
    ]
    return {name: outcome for outcome, name in re.findall(r'one "(\w+)" "(\w+)"', body)}


def test_every_variant_is_compiled() -> None:
    assert _computed().keys() == VARIANTS.keys()


@pytest.mark.parametrize("name", VARIANTS)
def test_the_compiler_shows_what_lean_computes(tmp_path: Path, name: str) -> None:
    case = VARIANTS[name]
    _build(tmp_path / "old", case, case.old)
    _build(tmp_path / "new", case, case.new)
    assert _outcome(tmp_path, case) == _computed()[name]
