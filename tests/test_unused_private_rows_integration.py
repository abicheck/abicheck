# SPDX-License-Identifier: Apache-2.0
"""Which private members the header reader calls unused.

The oracle is the one a consumer applies: the member's definition is edited
and the client, which calls everything the class offers, is compiled against
both headers. A member may be recorded as unused only if the client's machine
code is the same.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.source_scopes import scope_entries
from abicheck.model import source_name_table as keys

pytestmark = pytest.mark.integration

_CLASS = "class C { %s public: C(); int f(); %s };"
_CLIENT = "int c() { C x; %s; return x.f(); }"
_N = ("struct N { int a; };", "struct N { long b; int a; };")
_E = ("enum E { x, y };", "enum E { z, x, y };")

#: name: (member, its edit, other private members, public members, client use,
#: the row the reader must give, or ``None``)
CASES = {
    "pointer_member": (*_N, "N *p;", "", "", "type C::N"),
    "private_method_parameter": (*_N, "void h(N *);", "", "", "type C::N"),
    "in_an_array_bound": (*_N, "char p[sizeof(N)];", "", "", "type C::N"),
    "stored": (*_N, "N n;", "", "", None),
    "stored_through_typedef": (*_N, "typedef N T; T n[2];", "", "", None),
    "stored_in_a_template": (
        *_N,
        "template <class T> struct B { T t; }; B<N> n;",
        "",
        "",
        None,
    ),
    "base_of_a_member": (*_N, "struct M : N {}; M m;", "", "", None),
    "read_by_a_public_inline": (
        *_N,
        "N *p;",
        "int g() { return p->a; }",
        "x.g()",
        None,
    ),
    "read_through_a_private_inline": (
        *_N,
        "N *p; int h() { return p->a; }",
        "int g() { return h(); }",
        "x.g()",
        None,
    ),
    "returned_as_auto": (
        *_N,
        "",
        "auto g() { return N{}; }",
        "auto n = x.g(); (void)n.a",
        None,
    ),
    "used_by_a_friend": (
        *_N,
        "N *p; friend int look(C &c) { return c.p->a; }",
        "",
        "look(x)",
        None,
    ),
    "default_argument": (
        *_E,
        "",
        "int g(int v = y);",
        "x.g()",
        None,
    ),
    "enum_stored": (*_E, "E e;", "", "", "values C::E"),
    "enum_stored_with_initializer": (
        *_E,
        "E e = y;",
        "C(int) {}",
        "C z(1)",
        None,
    ),
    "enum_as_template_argument": (
        *_E,
        "template <int I> struct B { char c[I + 1]; }; B<y> b;",
        "",
        "",
        None,
    ),
    "enum_unused": (*_E, "int e;", "", "", "type C::E"),
    "enum_read_by_a_template": (
        *_E,
        "",
        "template <class T> int g(T t) { return t + y; }",
        "x.g(1)",
        None,
    ),
    "static_constant": (
        "static constexpr int k = 1;",
        "static constexpr int k = 2;",
        "",
        "",
        "",
        "symbol _ZN1C1kE",
    ),
    "static_constant_read": (
        "static constexpr int k = 1;",
        "static constexpr int k = 2;",
        "",
        "int g() { return k; }",
        "x.g()",
        None,
    ),
    "method_template": (
        "template <class T> int h() { return 1; }",
        "template <class T> int h() { return 2; }",
        "",
        "",
        "",
        "type C::h",
    ),
    "method_template_called": (
        "template <class T> int h() { return 1; }",
        "template <class T> int h() { return 2; }",
        "",
        "int g() { return h<int>(); }",
        "x.g()",
        None,
    ),
    "inline_method": (
        "int h() { return 1; }",
        "int h() { return 2; }",
        "",
        "",
        "",
        "symbol _ZN1C1hEv",
    ),
    "inline_method_called": (
        "int h() { return 1; }",
        "int h() { return 2; }",
        "",
        "int g() { return h(); }",
        "x.g()",
        None,
    ),
}


#: Declarations outside ``C`` that spell the private name, and whether they can
#: mean it: a class only through itself, its members and its friends.
OUTSIDE = {
    "another_class_type": ("struct D { struct N { int a; }; N n; };", _N, True),
    "another_class_inline": (
        "struct B { enum E { y = 5 }; int g() { E e = y; return e; } };",
        _E,
        True,
    ),
    "a_namespace_type": (
        "struct N { int a; }; inline int h(N *n) { return n->a; }",
        _N,
        True,
    ),
    "a_friend_function": ("inline int h(C *c) { return c->p->a; }", _N, False),
}


@pytest.mark.parametrize("name", OUTSIDE)
def test_a_homonym_outside_the_class_is_not_a_use(name: str, tmp_path: Path) -> None:
    outside, (member, edited), unused = OUTSIDE[name]
    subject = member.split()[1]
    pointer = "N *p;" if subject == "N" else ""
    if name == "a_friend_function":
        pointer += " friend int h(C *);"
    sides = []
    for side, text in (("old", member), ("new", edited)):
        header = _header(tmp_path / f"{side}.h", text, pointer, "")
        header.write_text(header.read_text() + outside + "\n")
        sides.append(header)
    use = {"a_friend_function": "h(&x)", "another_class_inline": "B{}.g()"}.get(
        name, ""
    )
    codes = {_code(tmp_path, header, use) for header in sides}
    assert (len(codes) == 1) is unused
    assert (f"type C::{subject}" in _rows(sides[0])) is unused


def _header(path: Path, member: str, private: str, public: str) -> Path:
    path.write_text(_CLASS % (f"{member} {private}", public) + "\n")
    return path


def _rows(header: Path) -> set[str]:
    command = [
        "clang++",
        "--target=x86_64-linux-gnu",
        "-std=c++17",
        "-fsyntax-only",
        "-xc++",
        str(header),
    ]
    done = subprocess.run(
        [*command, "-Xclang", "-ast-dump=json"], capture_output=True, check=True
    )
    return {
        key.removeprefix(keys.UNUSED_PRIVATE)
        for key, _, _ in scope_entries(json.loads(done.stdout))
        if key.startswith(keys.UNUSED_PRIVATE)
    }


def _code(directory: Path, header: Path, use: str) -> str:
    client = directory / "client.cpp"
    client.write_text(f'#include "{header.name}"\n{_CLIENT % use}\n')
    done = subprocess.run(
        ["g++", "-std=c++17", "-O0", "-S", "-o", "-", str(client)],
        capture_output=True,
        text=True,
        check=True,
    )
    return "\n".join(line for line in done.stdout.splitlines() if ".file" not in line)


@pytest.mark.parametrize("name", CASES)
def test_unused_members_leave_the_client_unchanged(name: str, tmp_path: Path) -> None:
    member, edited, private, public, use, row = CASES[name]
    old = _header(tmp_path / "old.h", member, private, public)
    new = _header(tmp_path / "new.h", edited, private, public)
    subject = member.split()[1] if member.split()[0] in {"struct", "enum"} else ""
    given = {
        r
        for r in _rows(old)
        if (subject and r.endswith(f"C::{subject}"))
        or (row is not None and r == row)
        or (not subject and not r.startswith("closed"))
    }
    assert given == ({row} if row else set())
    same = _code(tmp_path, old, use) == _code(tmp_path, new, use)
    if name == "in_an_array_bound":
        # The class's own size carries this change.
        assert not same
    else:
        assert same or row is None
        assert row is not None or not same
