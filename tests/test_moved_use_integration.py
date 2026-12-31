# SPDX-License-Identifier: Apache-2.0
"""What a client may do through a kept name, judged by the compiler.

The siblings of ``tests/test_moved_contracts_integration``: each edit leaves
every declaration in place and still refuses one use of the old name, or
respells a type and refuses none. g++ accepts the client of the old headers
against the new ones or not, and that alone decides ``CLEAN`` or ``SOURCE``.
"""

from __future__ import annotations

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


def _changed(old: str, new: str, leaf: str, client: str) -> tuple[str, str, str, str]:
    return old, new, leaf, client


_VIRTUAL = "struct S { virtual int f() { return 1; } virtual ~S() {} };"
_LONG = "struct S { int f(long) { return 1; } };"
_BASE = "struct P { int v; P(int q) : v(q) {} int f(int) { return 0; } };"
_EDITS = {
    "method_final": _changed(
        _VIRTUAL,
        _VIRTUAL.replace("f() {", "f() final {"),
        "S",
        "struct D : a::S { int f() override { return 2; } };",
    ),
    "method_overload_deleted": _changed(
        _LONG,
        _LONG.replace("};", "int f(int) = delete; };"),
        "S",
        "int c() { a::S s; return s.f(1); }",
    ),
    "template_method_overload_deleted": _changed(
        f"template <class T> {_LONG}",
        f"template <class T> {_LONG.replace('};', 'int f(int) = delete; };')}",
        "S",
        "int c() { a::S<int> s; return s.f(1); }",
    ),
    "function_overload_deleted": _changed(
        "inline int f(long) { return 1; }",
        "inline int f(long) { return 1; } int f(int) = delete;",
        "f",
        "int c() { return a::f(1); }",
    ),
    "new_deleted": _changed(
        "struct S { int x; };",
        "struct S { int x; static void *operator new(decltype(sizeof 0)) = delete; };",
        "S",
        "a::S *c() { return new a::S{1}; }",
    ),
    "address_deleted": _changed(
        "struct S { int x; };",
        "struct S { int x; S *operator&() = delete; };",
        "S",
        "a::S *c(a::S &s) { return &s; }",
    ),
    "friend_class_lost": _changed(
        "struct S { friend struct ::Peer; private: int x = 0; };",
        "struct S { private: int x = 0; };",
        "S",
        "struct Peer { int g(a::S &s) { return s.x; } };",
    ),
    "variable_not_constexpr": _changed(
        "inline constexpr double d = 1.5;",
        "inline const double d = 1.5;",
        "d",
        "constexpr double z = a::d;",
    ),
    "unnamed_member_renamed": _changed(
        "struct S { struct { int z; } w; };",
        "struct S { struct { int y; } w; };",
        "S",
        "int c(a::S &s) { return s.w.z; }",
    ),
    "typedef_name_of_a_struct": _changed(
        "typedef struct { int x; } S;",
        "typedef struct { int y; } S;",
        "S",
        "int c(a::S &s) { return s.x; }",
    ),
    "typedef_name_of_an_enum": _changed(
        "typedef enum { X = 1, Y = 2 } E;",
        "typedef enum { X = 1, Y = 3 } E;",
        "E; using b::X; using b::Y",
        "int c() { return a::Y; }",
    ),
    "function_specialization": _changed(
        "template <class T> int f(T) { return 1; } "
        "template <> inline int f<int>(int) { return 2; } "
        "template <class T> int g() { return 1; } "
        "template <> constexpr int g<int>() { return 2; }",
        "template <class T> int f(T) { return 1; } "
        "template <> inline int f<int>(int) { return 2; } "
        "template <class T> int g() { return 1; } "
        "template <> constexpr int g<long>() { return 2; }",
        "f; using b::g",
        "static_assert(a::g<int>() == 2); int c() { return a::f(1); }",
    ),
}

#: Every edit above without its change, each in a namespace of its own.
UNCHANGED = Case(
    "struct Peer;\n"
    + "\n".join(
        f"namespace {name} {{ namespace a {{ {old} }} }}"
        for name, (old, _, _, _) in _EDITS.items()
    ),
    "struct Peer;\n"
    + "\n".join(
        f"namespace {name} {{ namespace b {{ {old} }} "
        f"namespace a {{ using b::{leaf}; }} }}"
        for name, (old, _, leaf, _) in _EDITS.items()
    ),
    "\n".join(
        f"namespace {name} {{ {client} }}"
        for name, (_, _, _, client) in _EDITS.items()
        if name != "friend_class_lost"
    ),
    CLEAN,
)

_USING = "struct S : private P { using P::f; using P::P; };"
_WITH_BASE = {
    "base_member_lost": (_USING.replace("using P::f; ", ""), "return s.f(1);"),
    "constructor_lost": (_USING.replace("using P::P;", "S() : P(0) {}"), ""),
    "base_member_kept": (_USING, "return s.f(1);"),
    "base_member_joined": (
        _USING.replace("};", "int f(int *) { return 1; } };"),
        "return s.f(1);",
    ),
}
_HIDDEN = {
    "base_member_hidden": "int f(char *) { return 1; }",
    "base_member_replaced": "int f(int) { return 1; }",
}


def _with_base(old: str, new: str, client: str, expected: int) -> Case:
    return Case(
        f"namespace a {{ {_BASE} {old} }}",
        f"namespace b {{ {_BASE} {new} }}\nnamespace a {{ using b::P; using b::S; }}",
        client,
        expected,
    )


MOVED = {
    # The friend is a client's class, so both headers only declare it.
    name: Case(
        f"struct Peer;\nnamespace a {{ {old} }}",
        f"struct Peer;\nnamespace b {{ {new} }}\nnamespace a {{ using b::{leaf}; }}",
        client,
        # An old program holds the old number of a named enumerator.
        BINARY if name == "typedef_name_of_an_enum" else SOURCE,
    )
    for name, (old, new, leaf, client) in _EDITS.items()
}
MOVED["unchanged"] = UNCHANGED
MOVED |= {
    name: _with_base(
        _USING,
        new,
        f"int c() {{ a::S s(0); {use} return 0; }}",
        SOURCE if name.endswith("lost") else CLEAN,
    )
    for name, (new, use) in _WITH_BASE.items()
}
MOVED |= {
    name: _with_base(
        "struct S : P { using P::P; };",
        f"struct S : P {{ using P::P; {member} }};",
        "int c() { a::S s(0); return s.f(1); }",
        SOURCE if name.endswith("hidden") else CLEAN,
    )
    for name, member in _HIDDEN.items()
}
MOVED |= {
    f"enumerator_{word}": Case(
        f"enum : {word} {{ X = 1, Y = 2 }};",
        f"namespace n {{ enum : {now} {{ X = 1, Y = 2 }}; }}\nusing n::X; using n::Y;",
        f"static_assert(sizeof(X) == sizeof({word}));",
        CLEAN if word == now else SOURCE,
    )
    for word, now in (("unsigned char", "unsigned long"), ("short", "short"))
}

IN_PLACE = {
    "variable_not_constexpr": (
        "constexpr double d = 1.5; constexpr int k = 1; enum E { p }; constexpr E e = p;",
        "const double d = 1.5; constexpr int k = 1; enum E { p }; constexpr E e = p;",
        "constexpr double z = d;",
    ),
    "integral_variable_stays_constant": (
        "constexpr int k = 1; enum E { p }; constexpr E e = p;",
        "const int k = 1; enum E { p }; const E e = p;",
        "static_assert(k == 1 && e == p);",
    ),
    "array_new_deleted": (
        "struct S { int x; };",
        "struct S { int x; static void *operator new[](decltype(sizeof 0)) = delete; };",
        "S *c() { return new S[2]; }",
    ),
    "address_deleted": (
        "struct S { int x; };",
        "struct S { int x; const S *operator&() const = delete; };",
        "const S *c(const S &s) { return &s; }",
    ),
    "bitwise_and_deleted": (
        "struct S { int x; };",
        "struct S { int x; int operator&(int) const = delete; };",
        "const S *c(const S &s) { return &s; }",
    ),
}


def _versions(old: str, new: str, client: str, expected: int) -> Case:
    """``a::v1`` stays as a plain namespace and ``a::v2`` is the inline one."""
    return Case(
        f"namespace a {{ inline namespace v1 {{ {old} }} }}",
        f"namespace a {{ namespace v1 {{ {old} }} inline namespace v2 {{ {new} }} }}",
        client,
        expected,
    )


_S = "struct S { int x; S() : x(0) {} S(const S &) = default; struct N { int q; }; };"
_RICH = (
    "class C { int x; public: C(int v) : x(v) {} virtual ~C() {} "
    "int g(int q = 1) const { return x + q; } enum E { p, q }; struct N { E e; }; "
    "friend bool operator==(const C &l, const C &r) { return l.x == r.x; } "
    "static const int z = 2; }; "
    "inline int k(C c) { return c.g(1); } constexpr double d = 1.5; typedef C *P; "
    "template <class T> T id(T t) { return t; } "
    "template <class T> struct B { T t; C *c; struct I { T q; }; }; "
    "template <class T> using A = B<T *>; enum class G { m, n }; "
    "inline G h(P, B<int> &, A<int> *) { return G::m; }"
)
_USE_RICH = (
    "int c() { a::C s(1); a::C::N n{a::C::p}; a::B<int> b{1, &s}; a::A<int> x{}; "
    "constexpr double e = a::d; return s.g() + a::k(s) + n.e + (s == s) + int(e) "
    "+ a::id(a::C::z) + (a::h(&s, b, &x) == a::G::n); }"
)
_F = "template <class T> int f(T) { return 0; }"
VERSIONED = {
    "same": _versions(_RICH, _RICH, _USE_RICH, CLEAN),
    "same_with_more": _versions(
        _RICH,
        _RICH.replace("enum E", "int more() { return 1; } enum E"),
        _USE_RICH,
        CLEAN,
    ),
    "member_appended": _versions(
        "struct S { int x; };",
        "struct S { int x; long y; };",
        "int c() { a::S s{1}; return s.x; }",
        CLEAN,
    ),
    "member_put_first": _versions(
        "struct S { int *x; };",
        "struct S { int pad; int *x; };",
        "int i; a::S s{&i};",
        SOURCE,
    ),
    "nested_lost": _versions(
        _S, _S.replace("struct N { int q; };", ""), "a::S::N n{0};", SOURCE
    ),
    "final": _versions(
        _S, _S.replace("struct S {", "struct S final {"), "struct D : a::S {};", SOURCE
    ),
    "copy_deleted": _versions(
        _S,
        _S.replace("&) = default", "&) = delete"),
        "int c() { a::S s; a::S t(s); return t.x; }",
        SOURCE,
    ),
    "method_lost": _versions(
        _RICH,
        _RICH.replace("int g(int q = 1)", "int g(int q)"),
        "int c(a::C &s) { return s.g(); }",
        SOURCE,
    ),
    "became_abstract": _versions(
        "struct S { virtual ~S() {} };",
        "struct S { virtual ~S() {} virtual int f() = 0; };",
        "a::S s;",
        SOURCE,
    ),
    "template_head": _versions(
        "template <class T> struct B { T x; };",
        "template <class T, class U> struct B { T x; };",
        "a::B<int> b;",
        SOURCE,
    ),
    "template_constrained": _versions(
        _F,
        "template <class T, decltype(T().size()) = 0> int f(T) { return 0; }",
        "int c() { return a::f(1); }",
        SOURCE,
    ),
    "constant": _versions(
        "constexpr int k = 1;",
        "constexpr int k = 2;",
        "static_assert(a::k == 1);",
        SOURCE,
    ),
    "function_result": _versions(
        "struct S {}; inline int f(S) { return 1; }",
        "struct S {}; inline int *f(S) { return 0; }",
        "int c(a::S s) { return a::f(s); }",
        SOURCE,
    ),
}


def _check(case: Case, frontend: str, tmp_path: Path) -> set[tuple[str, str]]:
    from tests._elf_capability import freestanding_dso_driver

    # The base-class verdict needs the Itanium RTTI export table.
    driver = tuple(freestanding_dso_driver())
    _build(tmp_path / "old", case.old, case.old_code, driver=driver)
    _build(tmp_path / "new", case.new, case.new_code, driver=driver)
    assert _accepted(tmp_path / "old", case.client)
    assert _accepted(tmp_path / "new", case.client) == (case.expected != SOURCE)
    returncode, found = _compare(tmp_path, frontend)
    assert returncode == case.expected, found
    return set(found)


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", MOVED)
def test_a_use_of_a_moved_name(name: str, frontend: str, tmp_path: Path) -> None:
    _check(MOVED[name], frontend, tmp_path)


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", IN_PLACE)
def test_a_use_of_a_name_that_stayed(name: str, frontend: str, tmp_path: Path) -> None:
    old, new, client = IN_PLACE[name]
    kept = name in {"integral_variable_stays_constant", "bitwise_and_deleted"}
    _check(Case(old, new, client, CLEAN if kept else SOURCE), frontend, tmp_path)


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", VERSIONED)
def test_a_name_another_version_answers(
    name: str, frontend: str, tmp_path: Path
) -> None:
    found = _check(VERSIONED[name], frontend, tmp_path)
    told = {"same": False, "same_with_more": False}.get(name, True)
    assert (("using_declaration_removed", "a::v1") in found) == told


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("written", ["typedef S *P;", "{}"])
@pytest.mark.parametrize("scope", ["version", "shadow"])
def test_an_alias_hides_no_other_type(
    scope: str, written: str, frontend: str, tmp_path: Path
) -> None:
    """The returned pointer keeps its spelling and symbol, and an old program
    reads ``x`` where the new library keeps ``pad``."""
    returned = "S *" if written == "{}" else "P"
    code = "a::{0} a::f() {{ static S s{{{1}}}; return &s; }}"
    declared = f"namespace a {{ {written if written != '{}' else ''} {returned} f(); }}"
    now = "struct S { int pad; int x; };"
    headers = {
        "version": (
            "namespace a { inline namespace v1 { struct S { int x; }; } }",
            "namespace a { namespace v1 { struct S { int x; }; } "
            f"inline namespace v2 {{ {now} }} }}",
        ),
        "shadow": (
            "struct S { int x; };",
            f"struct S {{ int x; }}; namespace a {{ {now} }}",
        ),
    }[scope]
    old_code, new_code = code.format(returned, "0"), code.format(returned, "77, 0")
    if returned == "S *" and scope == "shadow":
        old_code = old_code.replace("a::S *", "S *", 1)
    _build(tmp_path / "old", f"{headers[0]}\n{declared}", old_code)
    _build(tmp_path / "new", f"{headers[1]}\n{declared}", new_code)
    returncode, found = _compare(tmp_path, frontend)
    assert returncode == BINARY, found
