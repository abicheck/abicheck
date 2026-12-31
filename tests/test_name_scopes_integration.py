# SPDX-License-Identifier: Apache-2.0
"""Moves between scopes, judged against the compiler.

Each case is an old header, a new one and one client of the old. Two oracles
that are not the checker's fix the expected answer: g++ accepts the client
against the new header or not, and the library's build says whether the old
symbols are still there. ``CLEAN`` is a move no consumer can see, ``SOURCE`` a
name that no longer compiles, ``BINARY`` a program that no longer links or
reads the wrong thing.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = pytest.mark.integration

CLEAN, SOURCE, BINARY = 0, 2, 4


class Case(NamedTuple):
    old: str
    new: str
    client: str
    expected: int
    #: Definitions for the library itself, per side.
    old_code: str = ""
    new_code: str = ""


_FN = "inline int f(int x) { return x; }"
_S = "struct S { int a; S *next; };"
_READ = "int c(a::S &s) { return s.next->a; }"
_CALL = "int c() { return a::f(7); }"
_BASE = "struct A { %s };\nstruct B : %s { int x; %s };"
_GET = "int g() const { return 1; }"
_USE_G = "int c(const B &b) { return b.g(); }"
_P = "class C { %s public: int f(); };"
_F = "int C::f() { return 1; }"
_C_USE = "int c(C &x) { return x.f(); }"

CASES = {
    # -- the entity moved and its old name still reaches it
    "type_alias": Case(
        f"namespace a {{ {_S} }}",
        f"namespace b {{ {_S} }}\nnamespace a {{ using S = b::S; }}",
        _READ,
        CLEAN,
    ),
    "type_using": Case(
        f"namespace a {{ {_S} }}",
        f"namespace a {{ namespace d {{ {_S} }} using d::S; }}",
        _READ,
        CLEAN,
    ),
    "type_inline_namespace": Case(
        f"namespace a {{ {_S} }}",
        f"namespace a {{ inline namespace v1 {{ {_S} }} }}",
        _READ,
        CLEAN,
    ),
    "type_renamed_with_alias": Case(
        "namespace n {}\nstruct Old { int a; };",
        "namespace n {}\nstruct New { int a; };\ntypedef New Old;",
        "int c(Old &o) { return o.a; }",
        CLEAN,
    ),
    "type_moved_away": Case(
        f"namespace a {{ {_S} }}\nnamespace b {{}}",
        f"namespace a {{}}\nnamespace b {{ {_S} }}",
        _READ,
        SOURCE,
    ),
    "enum_alias": Case(
        "namespace a { enum class E { x, y }; }",
        "namespace b { enum class E { x, y }; }\nnamespace a { using E = b::E; }",
        "int c() { return int(a::E::y); }",
        CLEAN,
    ),
    "function_using": Case(
        f"namespace a {{ {_FN} }}",
        f"namespace b {{ {_FN} }}\nnamespace a {{ using b::f; }}",
        _CALL,
        CLEAN,
    ),
    "function_using_directive": Case(
        f"namespace a {{ {_FN} }}",
        f"namespace b {{ {_FN} }}\nnamespace a {{ using namespace b; }}",
        _CALL,
        CLEAN,
    ),
    "function_one_overload_left_behind": Case(
        f"namespace a {{ {_FN} inline int f(const char *) {{ return 2; }} }}",
        f"namespace b {{ {_FN} }}\nnamespace a {{ using b::f; }}",
        'int c() { return a::f("x"); }',
        SOURCE,
    ),
    "function_using_other_signature": Case(
        f"namespace a {{ {_FN} }}",
        "namespace b { inline int f(int x, int y) { return x + y; } }\n"
        "namespace a { using b::f; }",
        _CALL,
        SOURCE,
    ),
    "function_exported": Case(
        "namespace a { int f(int); }",
        "namespace b { int f(int); }\nnamespace a { using b::f; }",
        _CALL,
        BINARY,
        "int a::f(int x) { return x; }",
        "int b::f(int x) { return x; }",
    ),
    "constant_using": Case(
        "namespace a { constexpr int k = 1; }",
        "namespace b { constexpr int k = 1; }\nnamespace a { using b::k; }",
        "static_assert(a::k == 1);",
        CLEAN,
    ),
    "constant_using_other_value": Case(
        "namespace a { constexpr int k = 1; }",
        "namespace b { constexpr int k = 2; }\nnamespace a { using b::k; }",
        "static_assert(a::k == 1);",
        SOURCE,
    ),
    "class_template_using": Case(
        "namespace a { template <class T> struct X { T t; }; }",
        "namespace b { template <class T> struct X { T t; }; }\n"
        "namespace a { using b::X; }",
        "int c(a::X<int> &x) { return x.t; }",
        CLEAN,
    ),
    "class_template_using_other_member": Case(
        "namespace a { template <class T> struct X { T t; }; }",
        "namespace b { template <class T> struct X { T u; }; }\n"
        "namespace a { using b::X; }",
        "int c(a::X<int> &x) { return x.t; }",
        SOURCE,
    ),
    "function_template_inline_namespace": Case(
        "namespace a { template <class T> T id(T t) { return t; } }",
        "namespace a { inline namespace v2 { "
        "template <class T> T id(T t) { return t; } } }",
        "int c() { return a::id(1); }",
        CLEAN,
    ),
    "function_template_left_behind": Case(
        "namespace a { template <class T> T id(T t) { return t; } }",
        "namespace a {}\nnamespace b { template <class T> T id(T t) { return t; } }",
        "int c() { return a::id(1); }",
        SOURCE,
    ),
    # -- an inline method pulled up to a base
    "method_to_public_base": Case(
        _BASE % ("", "A", _GET), _BASE % (_GET, "A", ""), _USE_G, CLEAN
    ),
    "method_to_private_base": Case(
        _BASE % ("", "private A", _GET),
        _BASE % (_GET, "private A", ""),
        _USE_G,
        SOURCE,
    ),
    "method_to_protected_member": Case(
        _BASE % ("", "A", _GET), _BASE % (f"protected: {_GET}", "A", ""), _USE_G, SOURCE
    ),
    "method_to_base_loses_const": Case(
        _BASE % ("", "A", _GET),
        _BASE % ("int g() { return 1; }", "A", ""),
        _USE_G,
        SOURCE,
    ),
    "method_to_base_hidden_by_overload": Case(
        _BASE % ("", "A", f"int g(int) const {{ return 2; }} {_GET}"),
        _BASE % (_GET, "A", "int g(int) const { return 2; }"),
        _USE_G,
        SOURCE,
    ),
    "exported_method_to_base": Case(
        _BASE % ("", "A", "int g() const;"),
        _BASE % ("int g() const;", "A", ""),
        _USE_G,
        BINARY,
        "int B::g() const { return 1; }",
        "int A::g() const { return 1; }",
    ),
    # -- versioned namespaces
    "old_version_kept": Case(
        "namespace a { inline namespace v1 { int f(int); } }",
        "namespace a { namespace v1 { int f(int); } "
        "inline namespace v2 { int f(int); } }",
        _CALL,
        CLEAN,
        "int a::v1::f(int x) { return x; }",
        "int a::v1::f(int x) { return x; } int a::v2::f(int x) { return x; }",
    ),
    "old_version_of_a_class_kept": Case(
        "namespace a { inline namespace v1 { struct S { int x; }; int f(S *); } }",
        "namespace a { namespace v1 { struct S { int x; }; int f(S *); } "
        "inline namespace v2 { struct S { int x; long y; }; int f(S *); } }",
        "int c(a::S &s) { return a::f(&s); }",
        CLEAN,
        "int a::v1::f(S *s) { return s->x; }",
        "int a::v1::f(S *s) { return s->x; } int a::v2::f(S *s) { return s->x; }",
    ),
    "old_version_of_a_class_grows": Case(
        "namespace a { inline namespace v1 { struct S { int x; }; int f(S *); } }",
        "namespace a { namespace v1 { struct S { int x; long y; }; int f(S *); } "
        "inline namespace v2 { struct S { int x; long y; }; int f(S *); } }",
        "int c(a::S &s) { return a::f(&s); }",
        BINARY,
        "int a::v1::f(S *s) { return s->x; }",
        "int a::v1::f(S *s) { return s->x; } int a::v2::f(S *s) { return s->x; }",
    ),
    "old_version_replaced": Case(
        "namespace a { inline namespace v1 { int f(int); } }",
        "namespace a { inline namespace v2 { int f(int); } }",
        _CALL,
        BINARY,
        "int a::v1::f(int x) { return x; }",
        "int a::v2::f(int x) { return x; }",
    ),
    "no_longer_inline": Case(
        "namespace a { inline namespace v1 { int f(int); } }",
        "namespace a { namespace v1 { int f(int); } }",
        _CALL,
        SOURCE,
        "int a::v1::f(int x) { return x; }",
        "int a::v1::f(int x) { return x; }",
    ),
    "became_inline": Case(
        "namespace a { namespace v1 { int f(int); } }",
        "namespace a { inline namespace v1 { int f(int); } }",
        "int c() { return a::v1::f(7); }",
        CLEAN,
        "int a::v1::f(int x) { return x; }",
        "int a::v1::f(int x) { return x; }",
    ),
    # -- a C symbol has one definition whatever namespace declares it
    "c_function_left_its_namespace": Case(
        'namespace a { extern "C" int f(int); }',
        'extern "C" int f(int);\nnamespace a {}',
        _CALL,
        SOURCE,
        "int a::f(int x) { return x; }",
        "int f(int x) { return x; }",
    ),
    "c_function_declared_in_both": Case(
        'namespace a { extern "C" int f(int); }',
        'extern "C" int f(int);\nnamespace a { using ::f; }',
        _CALL,
        CLEAN,
        "int a::f(int x) { return x; }",
        "int f(int x) { return x; }",
    ),
    "c_variable_moved": Case(
        'namespace a { extern "C" int v; }',
        'namespace a {}\nnamespace b { extern "C" int v; }',
        "int c() { return a::v; }",
        SOURCE,
        "int a::v = 1;",
        "int b::v = 1;",
    ),
    # -- the access of a nested type
    "nested_class_to_private": Case(
        "struct W { struct O { int a; }; int f(); };",
        "struct W { int f(); private: struct O { int a; }; };",
        "int c(W::O &o) { return o.a; }",
        SOURCE,
        "int W::f() { return 1; }",
        "int W::f() { return 1; }",
    ),
    "nested_typedef_to_protected": Case(
        "struct W { typedef int T; int f(); };",
        "struct W { int f(); protected: typedef int T; };",
        "W::T c;",
        SOURCE,
        "int W::f() { return 1; }",
        "int W::f() { return 1; }",
    ),
    "nested_enum_to_public": Case(
        "struct W { int f(); private: enum E { x }; };",
        "struct W { int f(); enum E { x }; };",
        "int c(W &w) { return w.f(); }",
        CLEAN,
        "int W::f() { return 1; }",
        "int W::f() { return 1; }",
    ),
    "nested_template_to_private": Case(
        "struct W { template <class T> struct O { T a; }; int f(); };",
        "struct W { int f(); private: template <class T> struct O { T a; }; };",
        "int c(W::O<int> &o) { return o.a; }",
        SOURCE,
        "int W::f() { return 1; }",
        "int W::f() { return 1; }",
    ),
    # -- private members no consumer's code refers to
    "private_nested_grows": Case(
        _P % "struct N { int a; }; N *p;",
        _P % "struct N { int a; long b; }; N *p;",
        _C_USE,
        CLEAN,
        _F,
        _F,
    ),
    "private_nested_stored_grows": Case(
        _P % "struct N { int a; }; N n;",
        _P % "struct N { int a; long b; }; N n;",
        _C_USE,
        BINARY,
        _F,
        _F,
    ),
    "private_enum_stored": Case(
        _P % "enum E { x, y }; E e;",
        _P % "enum E { x, z, y }; E e;",
        _C_USE,
        CLEAN,
        _F,
        _F,
    ),
    "private_enum_read_inline": Case(
        "class C { enum E { x, y }; E e; public: bool g() { return e == y; } int f(); };",
        "class C { enum E { x, z, y }; E e; "
        "public: bool g() { return e == y; } int f(); };",
        "bool c(C &x) { return x.g(); }",
        BINARY,
        _F,
        _F,
    ),
    "private_enum_as_initializer": Case(
        _P % "enum E { x, y }; E e = y;",
        _P % "enum E { x, z, y }; E e = y;",
        _C_USE,
        BINARY,
        _F,
        _F,
    ),
    "private_inline_method_changes": Case(
        _P % "int h(int x) { return x; }",
        _P % "long h(long x) { return x; }",
        _C_USE,
        CLEAN,
        _F,
        _F,
    ),
    "private_exported_method_removed": Case(
        _P % "int h(int x);",
        _P % "",
        _C_USE,
        CLEAN,  # no code outside the library can call it
        _F + "int C::h(int x) { return x; }",
        _F,
    ),
    "private_static_constant": Case(
        _P % "static constexpr int k = 1;",
        _P % "static constexpr long k = 2;",
        _C_USE,
        CLEAN,
        _F,
        _F,
    ),
    "private_template_method_removed": Case(
        _P % "template <class T> int h() { return 1; }", _P % "", _C_USE, CLEAN, _F, _F
    ),
    "private_constructor_explicit": Case(
        _P % "C(int) {}", _P % "explicit C(int) {}", _C_USE, CLEAN, _F, _F
    ),
    "private_member_lost_mutable": Case(
        _P % "mutable int m;", _P % "int m;", _C_USE, CLEAN, _F, _F
    ),
    "public_member_lost_mutable": Case(
        "class C { mutable int p; public: mutable int m; int f(); };",
        "class C { mutable int p; public: int m; int f(); };",
        "void c(const C &x) { x.m = 1; }",
        SOURCE,
        _F,
        _F,
    ),
    "private_member_lost_mutable_for_a_template": Case(
        "class C { mutable int m; public: template <class T> void g(T t) const "
        "{ m = t; } int f(); };",
        "class C { int m; public: template <class T> void g(T t) const "
        "{ m = t; } int f(); };",
        "void c(const C &x) { x.g(1); }",
        SOURCE,
        _F,
        _F,
    ),
    "public_constructor_explicit": Case(
        "class C { public: C(int) {} int f(); };",
        "class C { public: explicit C(int) {} int f(); };",
        "int c() { C x = 1; return x.f(); }",
        SOURCE,
        _F,
        _F,
    ),
    "private_constructor_explicit_for_a_template": Case(
        "class C { C(int) {} public: template <class T> static C g(T t) "
        "{ return t; } int f(); };",
        "class C { explicit C(int) {} public: template <class T> static C g(T t) "
        "{ return t; } int f(); };",
        "int c() { return C::g(1).f(); }",
        SOURCE,
        _F,
        _F,
    ),
    "private_virtual_method_removed": Case(
        _P % "virtual int h() { return 1; }",
        _P % "",
        _C_USE,
        BINARY,
        _F,
        _F,
    ),
    "private_type_of_a_friend": Case(
        _P % "struct N { int a; }; friend struct D; N *p;",
        _P % "struct N { long b; int a; }; friend struct D; N *p;",
        _C_USE,
        BINARY,
        _F,
        _F,
    ),
    # -- literal operators, which one front end leaves out of its output
    "literal_operator_return": Case(
        'double operator""_deg(long double);',
        'float operator""_deg(long double);',
        "double c() { return 1.5_deg; }",
        BINARY,
        'double operator""_deg(long double x) { return x; }',
        'float operator""_deg(long double x) { return x; }',
    ),
    "literal_operator_namespace": Case(
        'namespace a { constexpr int operator""_k(unsigned long long x) '
        "{ return x; } }\nnamespace b {}",
        'namespace a {}\nnamespace b { constexpr int operator""_k('
        "unsigned long long x) { return x; } }",
        "using namespace a;\nint c() { return 3_k; }",
        SOURCE,
    ),
    "literal_operator_renamed": Case(
        'constexpr int operator""_k(unsigned long long x) { return x; }',
        'constexpr int operator""_km(unsigned long long x) { return x; }',
        "int c() { return 3_k; }",
        SOURCE,
    ),
    "literal_operator_inline_namespace": Case(
        'namespace a { constexpr int operator""_k(unsigned long long x) '
        "{ return x; } }",
        'namespace a { inline namespace lit { constexpr int operator""_k('
        "unsigned long long x) { return x; } } }",
        "using namespace a;\nint c() { return 3_k; }",
        CLEAN,
    ),
    # -- an unqualified call finds a function in its argument's namespace
    "type_left_its_functions": Case(
        "namespace a { struct S { int a; }; inline int f(const S &s) { return s.a; } }",
        "namespace b { struct S { int a; }; }\nnamespace a { using b::S; "
        "inline int f(const S &s) { return s.a; } }",
        "int c(a::S &s) { return f(s); }",
        SOURCE,
    ),
    "type_left_its_operator": Case(
        "namespace a { struct S { int a; }; inline bool operator==(const S &x, "
        "const S &y) { return x.a == y.a; } }",
        "namespace b { struct S { int a; }; }\nnamespace a { using b::S; inline "
        "bool operator==(const S &x, const S &y) { return x.a == y.a; } }",
        "bool c(a::S &s) { return s == s; }",
        SOURCE,
    ),
    "function_behind_a_directive": Case(
        "namespace a { struct S { int a; }; inline int f(const S &s) { return s.a; } }",
        "namespace a { struct S { int a; }; }\nnamespace b { inline int f(const "
        "a::S &s) { return s.a; } }\nnamespace a { using namespace b; }",
        "int c(a::S &s) { return f(s); }",
        SOURCE,
    ),
    "function_offered_beside_its_type": Case(
        "namespace a { struct S { int a; }; inline int f(const S &s) { return s.a; } }",
        "namespace a { struct S { int a; }; namespace d { inline int f(const "
        "S &s) { return s.a; } } using d::f; }",
        "int c(a::S &s) { return f(s) + a::f(s); }",
        CLEAN,
    ),
    "type_moved_with_its_operator": Case(
        "namespace a { struct S { int a; }; inline bool operator==(const S &x, "
        "const S &y) { return x.a == y.a; } }",
        "namespace b { struct S { int a; }; inline bool operator==(const S &x, "
        "const S &y) { return x.a == y.a; } }\n"
        "namespace a { using b::S; using b::operator==; }",
        "bool c(a::S &s) { return s == s && a::operator==(s, s); }",
        CLEAN,
    ),
    "literal_operator_unchanged": Case(
        'namespace a { int operator""_k(unsigned long long); }',
        'namespace a { int operator""_k(unsigned long long x); }',
        "using namespace a;\nint c() { return 3_k; }",
        CLEAN,
        'int a::operator""_k(unsigned long long x) { return x; }',
        'int a::operator""_k(unsigned long long x) { return x; }',
    ),
}


def _build(
    directory: Path, header: str, code: str, *, driver: tuple[str, ...] = ("g++",)
) -> None:
    directory.mkdir()
    (directory / "api.h").write_text(f"#pragma once\n{header}\nint anchor();\n")
    (directory / "lib.cpp").write_text(
        f'#include "api.h"\n{code}\nint anchor() {{ return 0; }}\n'
    )
    subprocess.run(
        [*driver, "-std=c++17", "-shared", "-fPIC", "-s"]
        + [str(directory / "lib.cpp"), "-o", str(directory / "liba.so")],
        check=True,
        capture_output=True,
    )


def _accepted(directory: Path, client: str) -> bool:
    (directory / "client.cpp").write_text(f'#include "api.h"\n{client}\n')
    command = ["g++", "-std=c++17", "-fsyntax-only", str(directory / "client.cpp")]
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", CASES)
def test_moves_between_scopes(name: str, frontend: str, tmp_path: Path) -> None:
    case = CASES[name]
    _build(tmp_path / "old", case.old, case.old_code)
    _build(tmp_path / "new", case.new, case.new_code)
    assert _accepted(tmp_path / "old", case.client)
    assert _accepted(tmp_path / "new", case.client) == (case.expected != SOURCE)

    returncode, found = _compare(tmp_path, frontend)
    assert returncode == case.expected, found


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("struct S { int a; };", "struct S { int a; long b; };"),
        ("struct S { int a; int b; };", "struct S { int b; int a; };"),
        ("struct S { int a; };", "struct S { unsigned a; };"),
        ("struct S { int a; };", "struct S { private: int a; };"),
        ("enum S { x, y };", "enum S { y, x };"),
    ],
    ids=["larger", "reordered", "retyped", "less_accessible", "renumbered"],
)
def test_an_old_name_for_another_definition_still_gates(
    old: str, new: str, frontend: str, tmp_path: Path
) -> None:
    """The kept name is no reason to accept a type that is not the same one."""
    _build(tmp_path / "old", f"namespace a {{ {old} }}", "")
    header = f"namespace b {{ {new} }}\nnamespace a {{ using S = b::S; }}"
    _build(tmp_path / "new", header, "")
    returncode, found = _compare(tmp_path, frontend)
    assert returncode in {SOURCE, BINARY}, found


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_an_access_change_names_each_nested_type(frontend: str, tmp_path: Path) -> None:
    wide = "struct W { struct O {}; enum E { x }; typedef int T; };"
    narrow = (
        "struct W { private: struct O {}; enum E { x }; protected: typedef int T; };"
    )
    _build(tmp_path / "old", wide, "")
    _build(tmp_path / "new", narrow, "")
    returncode, found = _compare(tmp_path, frontend)
    assert returncode == SOURCE
    assert {("type_access_changed", f"W::{t}") for t in "OET"} <= set(found)

    (tmp_path / "new").rename(tmp_path / "narrow")
    (tmp_path / "old").rename(tmp_path / "new")
    (tmp_path / "narrow").rename(tmp_path / "old")
    returncode, found = _compare(tmp_path, frontend)
    assert returncode == CLEAN
    assert {("type_access_widened", f"W::{t}") for t in "OET"} <= set(found)


def _compare(root: Path, frontend: str) -> tuple[int, list[tuple[str, str]]]:
    config = root / "config.yml"
    config.write_text(f"compile:\n  std: c++17\n  frontend: {frontend}\n")
    done = subprocess.run(
        abicheck_command("compare")
        + [str(root / side / "liba.so") for side in ("old", "new")]
        + [f"-H{side}={root / side / 'api.h'}" for side in ("old", "new")]
        + ["--config", str(config), "-o", "json=-"],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert done.stdout.startswith("{"), done.stderr
    found = [(c["kind"], c["symbol"]) for c in json.loads(done.stdout)["changes"]]
    return done.returncode, found
