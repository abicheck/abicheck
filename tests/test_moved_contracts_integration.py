# SPDX-License-Identifier: Apache-2.0
"""A kept name is kept only with the whole contract behind it.

Each case moves one declaration and leaves its old name in place, or replaces
an inline namespace. The compiler is the oracle: g++ accepts one client of the
old headers against the new ones or not, and that decides whether the move is
silent. ``BINARY`` is reserved for a move whose exported symbols or layout no
longer serve a built program, which the client's text cannot show.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.test_name_scopes_integration import (
    BINARY,
    CLEAN,
    SOURCE,
    Case,
    _accepted,
    _build,
    _compare,
)

pytestmark = pytest.mark.integration

_CLASS = (
    "struct S { int x; S(int v) : x(v) {} S(const S &) = default; "
    "S &operator=(const S &) = default; struct N { int q; }; enum E { p, r }; "
    "enum { U = 4 }; typedef int T; static constexpr int k = 1; "
    "int g() const { return x; } explicit operator bool() const { return x; } "
    "friend bool operator==(const S &l, const S &r) { return l.x == r.x; } };"
)
_USE = (
    "int c() { a::S s(1); a::S t(s); t = s; a::S::N n{1}; "
    "a::S::T v = a::S::k + a::S::p + a::S::U; "
    "return s.g() + n.q + v + (s == t) + bool(s); }"
)
_PLAIN = "struct S { int x; };"
_VIRTUAL = (
    "struct S { virtual int f() { return 1; } virtual int g() { return 2; } "
    "virtual ~S() {} };"
)
_TEMPLATE = (
    "template <class T> struct B { T v; static constexpr int k = 1; "
    "struct N { T q; }; enum E { p, r }; static int h() { return 1; } "
    "typedef T X; };"
)
_USE_T = (
    "int c() { a::B<int> b{1}; a::B<int>::N n{1}; a::B<int>::X x = 1; "
    "return b.v + n.q + x + b.k + b.p + a::B<int>::h(); }"
)
_SPECIAL = (
    "template <class T> struct B { T v; }; template <> struct B<int> { long w; };"
)
_ID = "template <class T> T id(T t) { return t; }"
_IF_INT = "std::enable_if_t<std::is_integral<T>::value, %s>"


def _moved(old: str, new: str, leaf: str, client: str, expected: int) -> Case:
    return Case(
        f"#include <type_traits>\nnamespace a {{ {old} }}",
        f"#include <type_traits>\nnamespace b {{ {new} }}\n"
        f"namespace a {{ using b::{leaf}; }}",
        client,
        expected,
    )


def _class(change: tuple[str, str], client: str = _USE) -> Case:
    assert change[0] in _CLASS
    return _moved(_CLASS, _CLASS.replace(*change), "S", client, SOURCE)


def _template(change: tuple[str, str], client: str = _USE_T) -> Case:
    assert change[0] in _TEMPLATE
    return _moved(_TEMPLATE, _TEMPLATE.replace(*change), "B", client, SOURCE)


MOVED = {
    "class_same": _moved(_CLASS, _CLASS, "S", _USE, CLEAN),
    "class_gained_members": _moved(
        _CLASS,
        _CLASS.replace("int g()", "int g2() const { return 2; } struct M {}; int g()"),
        "S",
        _USE,
        CLEAN,
    ),
    "class_nested_lost": _class(("struct N { int q; };", "")),
    "class_nested_private": _class(
        ("struct N { int q; };", "private: struct N { int q; }; public:")
    ),
    "class_nested_final": _class(
        ("struct N {", "struct N final {"), "struct D : a::S::N {};"
    ),
    "class_enum_renumbered": _moved(
        _CLASS,
        _CLASS.replace("enum E { p, r };", "enum E { r, p };"),
        "S",
        "int c() { return a::S::p; }",
        BINARY,
    ),
    "class_unnamed_enum_lost": _class(("enum { U = 4 };", "")),
    "class_typedef_changed": _class(
        ("typedef int T;", "typedef long T;"), "a::S::T t; int *p = &t;"
    ),
    "class_copy_deleted": _class(("S(const S &) = default;", "S(const S &) = delete;")),
    "class_assignment_deleted": _class(
        ("operator=(const S &) = default;", "operator=(const S &) = delete;")
    ),
    "class_final": _class(
        ("struct S {", "struct S final {"), "struct D : a::S { D() : a::S(1) {} };"
    ),
    "class_friend_lost": _class(
        ("friend bool operator==(const S &l, const S &r) { return l.x == r.x; }", "")
    ),
    "plain_defaulted_members": _moved(
        _PLAIN,
        "struct S { int x; S() = default; S(const S &) = default; };",
        "S",
        "int c() { a::S s; s.x = 1; a::S t = s; return t.x; }",
        CLEAN,
    ),
    "plain_no_aggregate": _moved(
        _PLAIN,
        "struct S { int x; S() {} };",
        "S",
        "int c() { a::S s{1}; return s.x; }",
        SOURCE,
    ),
    "plain_destructor_deleted": _moved(
        _PLAIN,
        "struct S { int x; ~S() = delete; };",
        "S",
        "int c() { a::S s{1}; return s.x; }",
        SOURCE,
    ),
    "virtual_same": _moved(
        _VIRTUAL, _VIRTUAL, "S", "struct D : a::S { int f() override; };", CLEAN
    ),
    "virtual_became_pure": _moved(
        _VIRTUAL,
        _VIRTUAL.replace("int f() { return 1; }", "int f() = 0;"),
        "S",
        "int c(a::S &s) { return s.f(); }",
        BINARY,
    ),
    "template_same": _moved(_TEMPLATE, _TEMPLATE, "B", _USE_T, CLEAN),
    "template_default_parameter_added": _moved(
        _TEMPLATE,
        _TEMPLATE.replace("<class T>", "<class T, class U = int>"),
        "B",
        _USE_T,
        CLEAN,
    ),
    "template_parameter_added": _template(("<class T>", "<class T, class U>")),
    "template_final": _template(
        ("struct B", "struct B final"), "struct D : a::B<int> {};"
    ),
    "template_constant": _template(
        ("k = 1", "k = 2"), "static_assert(a::B<int>::k == 1);"
    ),
    "template_nested_changed": _template(("struct N { T q; };", "struct N { T *q; };")),
    "template_alias_changed": _template(("typedef T X", "typedef T *X")),
    "template_default_changed": _moved(
        "template <class T, class U = int> struct B { T v; U u; };",
        "template <class T, class U = long long> struct B { T v; U u; };",
        "B",
        "static_assert(sizeof(a::B<int>) == 8);",
        SOURCE,
    ),
    "specialization_same": _moved(
        _SPECIAL, _SPECIAL, "B", "int c() { a::B<int> b{1}; return b.w; }", CLEAN
    ),
    "specialization_lost": _moved(
        _SPECIAL,
        "template <class T> struct B { T v; };",
        "B",
        "int c() { a::B<int> b{1}; return b.w; }",
        SOURCE,
    ),
    "function_parameter_renamed": _moved(
        _ID, _ID.replace("T", "W"), "id", "double c() { return a::id(1.5); }", CLEAN
    ),
    "function_constrained": _moved(
        _ID,
        f"template <class T, {_IF_INT % 'int'} = 0> T id(T t) {{ return t; }}",
        "id",
        "double c() { return a::id(1.5); }",
        SOURCE,
    ),
    "function_result_constrained": _moved(
        _ID,
        f"template <class T> {_IF_INT % 'T'} id(T t) {{ return t; }}",
        "id",
        "double c() { return a::id(1.5); }",
        SOURCE,
    ),
    "function_not_constexpr": _moved(
        _ID.replace("> T", "> constexpr T"),
        _ID,
        "id",
        "static_assert(a::id(1) == 1);",
        SOURCE,
    ),
    "alias_template_renamed_parameter": _moved(
        "template <class T> using P = T *;",
        "template <class W> using P = W *;",
        "P",
        "a::P<int> p;",
        CLEAN,
    ),
    "alias_template_head": _moved(
        "template <class T> using P = T *;",
        "template <class T, class U> using P = T *;",
        "P",
        "a::P<int> p;",
        SOURCE,
    ),
    "variable_template_value": _moved(
        "template <class T> constexpr int z = 4;",
        "template <class T> constexpr int z = 5;",
        "z",
        "static_assert(a::z<int> == 4);",
        SOURCE,
    ),
}

_ENUM = "enum { VER = 1, MAXN = 16 };"
_USE_ENUM = "int c() { return VER + MAXN; }"
UNNAMED = {
    "into_namespace": Case(_ENUM, f"namespace q {{ {_ENUM} }}", _USE_ENUM, SOURCE),
    "into_class": Case(_ENUM, f"struct K {{ {_ENUM} }};", _USE_ENUM, SOURCE),
    "out_of_namespace": Case(
        f"namespace q {{ {_ENUM} }}", _ENUM, "int c() { return q::VER; }", SOURCE
    ),
    "one_name_kept": Case(
        _ENUM, f"namespace q {{ {_ENUM} }}\nusing q::VER;", _USE_ENUM, SOURCE
    ),
    "both_names_kept": Case(
        _ENUM,
        f"namespace q {{ {_ENUM} }}\nusing q::VER; using q::MAXN;",
        _USE_ENUM,
        CLEAN,
    ),
    "directive": Case(
        _ENUM, f"namespace q {{ {_ENUM} }}\nusing namespace q;", _USE_ENUM, CLEAN
    ),
    "inline_namespace": Case(
        f"namespace q {{ {_ENUM} }}",
        f"namespace q {{ inline namespace v1 {{ {_ENUM} }} }}",
        "int c() { return q::VER; }",
        CLEAN,
    ),
    "named_type_into_namespace": Case(
        _PLAIN, f"namespace q {{ {_PLAIN} }}", "S s;", SOURCE
    ),
    "named_type_into_class": Case(_PLAIN, f"struct K {{ {_PLAIN} }};", "S s;", SOURCE),
}


def _versions(
    body: str, declared: str, client: str, code: str, expected: int, new: str = "v2"
) -> Case:
    header = "namespace a {{ inline namespace {} {{ {} }} }}\n{}"
    return Case(
        header.format("v1", body, declared),
        header.format(new, body, declared),
        client,
        expected,
        code,
        code,
    )


_E = "enum class E { x };"
#: The definitions are the same in both versions, so built code goes on; who
#: wrote the version does not compile. A changed definition is reported on it.
VERSIONED = {
    "returned_class": _versions(
        _PLAIN, "a::S f();", "a::v1::S s = f();", "a::S f() { return {}; }", SOURCE
    ),
    "returned_enum": _versions(
        _E, "a::E f();", "a::v1::E s = f();", "a::E f() { return {}; }", SOURCE
    ),
    "returned_handle": _versions(
        "struct O;",
        "a::O *f();",
        "a::v1::O *s = f();",
        "a::O *f() { return 0; }",
        SOURCE,
    ),
    "returned_specialization": _versions(
        "template <class T> struct V { T *p; };",
        "a::V<int> f();",
        "a::v1::V<int> s = f();",
        "a::V<int> f() { return {}; }",
        SOURCE,
    ),
    "field": _versions(
        _PLAIN, "struct H { a::S s; };", "H h; a::v1::S &s = h.s;", "", SOURCE
    ),
    "returned_class_that_grew": Case(
        "namespace a { inline namespace v1 { struct S { int x; }; } }\na::S f();",
        "namespace a { inline namespace v2 { struct S { int x; long y; }; } }\n"
        "a::S f();",
        "a::S s = f();",
        BINARY,
        "a::S f() { return {}; }",
        "a::S f() { return {}; }",
    ),
    "nothing_built_names_it": _versions(_PLAIN, "", "a::v1::S s;", "", SOURCE),
    "header_only_alias": _versions("typedef int T;", "", "a::v1::T s;", "", SOURCE),
    "one_version": _versions(
        _PLAIN + _E,
        "a::S f(); a::E g();",
        "a::v1::S s = f(); a::v1::E e = g();",
        "a::S f() { return {}; } a::E g() { return {}; }",
        CLEAN,
        "v1",
    ),
    "first_version": Case(
        f"namespace a {{ {_PLAIN} {_E} }}\na::S f(); a::E g();",
        f"namespace a {{ inline namespace v1 {{ {_PLAIN} {_E} }} }}\na::S f(); a::E g();",
        "a::S s = f(); a::E e = g();",
        CLEAN,
        "a::S f() { return {}; } a::E g() { return {}; }",
        "a::S f() { return {}; } a::E g() { return {}; }",
    ),
    "header_only_version_kept": Case(
        f"namespace a {{ inline namespace v1 {{ {_PLAIN} }} }}",
        f"namespace a {{ namespace v1 {{ {_PLAIN} }} "
        "inline namespace v2 { struct S { int x; long y; }; } }",
        "a::v1::S s;",
        CLEAN,
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(case, id=f"{table}-{name}")
        for table, cases in (
            ("moved", MOVED),
            ("unnamed", UNNAMED),
            ("versioned", VERSIONED),
        )
        for name, case in cases.items()
    ],
)
def test_a_name_is_kept_with_its_contract(
    case: Case, frontend: str, tmp_path: Path
) -> None:
    _build(tmp_path / "old", case.old, case.old_code)
    _build(tmp_path / "new", case.new, case.new_code)
    assert _accepted(tmp_path / "old", case.client)
    assert _accepted(tmp_path / "new", case.client) == (case.expected != SOURCE)

    returncode, found = _compare(tmp_path, frontend)
    assert returncode == case.expected, found


@pytest.mark.parametrize("space", ["v1", "abi"])
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("struct S { int i; int j; };", "struct S { int i; int j; };"),
        ("struct S { int i; int j; };", "struct S { int j; int i; };"),
        ("struct S { int i; };", "struct S { int i; long l; };"),
        ("enum class S { x, y };", "enum class S { x, y };"),
        ("enum class S { x, y };", "enum class S { y, x };"),
    ],
    ids=["same", "reordered", "larger", "enum_same", "enum_renumbered"],
)
def test_debug_information_follows_a_type_into_an_inline_namespace(
    old: str, new: str, space: str, tmp_path: Path
) -> None:
    """The symbol keeps its name, so only the definition decides."""
    inline = f"inline namespace {space} {{ {new} }}"
    for side, body in (("old", old), ("new", inline)):
        source = tmp_path / f"{side}.cpp"
        source.write_text(f"namespace a {{ {body} }}\na::S f() {{ return {{}}; }}\n")
        subprocess.run(
            ["g++", "-g", "-shared", "-fPIC", str(source)]
            + ["-o", str(tmp_path / f"{side}.so")],
            check=True,
            capture_output=True,
        )
    from click.testing import CliRunner

    from abicheck.cli import main

    paths = [str(tmp_path / f"{side}.so") for side in ("old", "new")]
    result = CliRunner().invoke(main, ["compare", *paths, "-o", "json=-"])
    assert result.exit_code == (CLEAN if old == new else BINARY), result.output
