# SPDX-License-Identifier: Apache-2.0
"""Class members, bases and constants, judged by a program built on each side.

Bug class: a finding about a declaration in a class (or a constant) was graded
by its kind and not by what a client loses. The oracle is the client. A program
is built against the old header and library and then run against the new library;
it is also built again against the new header.

* the old program fails or prints something else: ``BREAKING``;
* it runs as before, but does not build again: ``API_BREAK``;
* both work: nothing stronger than ``COMPATIBLE_WITH_RISK``.

The checker reads the stripped libraries and the headers, with each backend.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(
        not (shutil.which("g++") and shutil.which("clang++")),
        reason="needs g++/clang++",
    ),
]

BREAKS = "BREAKING"
SOURCE = "API_BREAK"
RISK = "COMPATIBLE_WITH_RISK"
QUIET = "COMPATIBLE"


class Case(NamedTuple):
    old: str
    new: str
    #: The statements of the client's ``main``; they print what they read.
    client: str
    verdict: str
    old_source: str = ""
    new_source: str = ""
    lang: str = "c++"


_E = "struct E {}; "
_PQ = "struct P { int g(int x) { return x; } }; "

CASES = {
    # -- an aggregate and its base list
    "aggregate_gains_empty_base": Case(
        _E + "struct S { int a, b; };",
        _E + "struct S : E { int a, b; };",
        'S s{1, 2}; printf("%d", s.b);',
        SOURCE,
    ),
    "aggregate_gains_second_base": Case(
        _E + "struct T {}; struct S : E { int a; };",
        _E + "struct T {}; struct S : E, T { int a; };",
        'S s{{}, 2}; printf("%d", s.a);',
        SOURCE,
    ),
    "aggregate_field_hoisted": Case(
        "struct S { int a, b; };",
        "struct A { int a; }; struct S : A { int b; };",
        'S s{.a = 1, .b = 2}; printf("%d", s.b);',
        SOURCE,
    ),
    "class_with_constructor_gains_empty_base": Case(
        _E + "struct S { S() : a(1) {} int a; };",
        _E + "struct S : E { S() : a(1) {} int a; };",
        'S s; printf("%d", s.a);',
        RISK,
    ),
    # -- a using-declaration that leaves with its base
    "using_and_private_base_lost": Case(
        _PQ + "struct D : private P { using P::g; int v; };",
        _PQ + "struct D { int v; };",
        'D d; printf("%d", d.g(3));',
        SOURCE,
    ),
    "using_lost_one_overload_kept": Case(
        _PQ
        + "struct D : private P { using P::g; int g(char *) { return 1; } int v; };",
        _PQ + "struct D { int g(char *) { return 1; } int v; };",
        'D d; printf("%d", d.g(3));',
        SOURCE,
    ),
    "using_type_and_private_base_lost": Case(
        "struct P { typedef int T; }; struct D : private P { using P::T; int v; };",
        "struct P { typedef int T; }; struct D { int v; };",
        'D::T t = 4; printf("%d", t);',
        SOURCE,
    ),
    "using_replaced_by_own_member": Case(
        _PQ + "struct D : private P { using P::g; int v; };",
        _PQ + "struct D { int g(int x) { return x; } int v; };",
        'D d; printf("%d", d.g(3));',
        RISK,
    ),
    # -- a class that a friend declaration alone names
    "dropped_member_of_a_friend_only_class": Case(
        "class P { struct B; friend struct B; ~P(); public: static P *make(); int v; };",
        "class P { friend struct B; ~P(); public: static P *make(); int v; };",
        'printf("%d", P::make()->v);',
        QUIET,
        "P::~P() {} P *P::make() { static char s[sizeof(P)]; return (P *)s; }",
        "P::~P() {} P *P::make() { static char s[sizeof(P)]; return (P *)s; }",
    ),
    # -- private names and their homonyms
    "private_enum_beside_a_public_homonym": Case(
        "class A { enum K { a = 1 }; public: int v; }; "
        "struct B { enum K { x = 5 }; int g() { return x; } };",
        "class A { enum K { a = 2 }; public: int v; }; "
        "struct B { enum K { x = 5 }; int g() { return x; } };",
        'A a{}; B b; printf("%d %d", a.v, b.g());',
        QUIET,
    ),
    "private_constant_beside_a_public_homonym": Case(
        "class A { static constexpr int k = 1; public: int v; }; "
        "struct B { static constexpr int k = 5; }; "
        "struct D : B { int g() { return 2 * k; } };",
        "class A { static constexpr long k = 1; public: int v; }; "
        "struct B { static constexpr int k = 5; }; "
        "struct D : B { int g() { return 2 * k; } };",
        'A a{}; D d; printf("%d %d", a.v, d.g());',
        QUIET,
    ),
    # -- floating constants
    "floating_constant_respelled": Case(
        "constexpr double r = 0.5; const float f = 0.25f;",
        "constexpr double r = 1.0 / 2; const float f = 1.0f / 4;",
        'printf("%g %g", r, f);',
        QUIET,
    ),
    # -- a constant's form in C
    "c_constant_becomes_a_macro": Case(
        "static const int kMax = 16;",
        "#define kMax 16",
        'printf("%d", kMax);',
        RISK,
        lang="c",
    ),
    "c_macro_becomes_a_constant": Case(
        "#define kMax 16",
        "static const int kMax = 16;",
        'static char b[kMax]; printf("%d", (int)sizeof b);',
        SOURCE,
        lang="c",
    ),
    # -- the library's copy of an inline function
    "inline_member_replaced": Case(
        "struct L { bool operator()(int a, int b) const { return a < b; } };",
        "struct L { bool less(int a, int b) const { return a < b; } };",
        'L l; printf("%d", l(1, 2));',
        SOURCE,
        "int use(L *l) { return (*l)(1, 2); }",
        "int use(L *l) { return l->less(1, 2); }",
    ),
    "inline_functions_removed": Case(
        "struct L { L() : g(1) {} L(int); int late(); static int s() { return 3; } "
        "int g; }; inline L::L(int a) : g(a) {} inline int L::late() { return g; } "
        "namespace n { inline int k() { return 7; } }",
        "struct L { L() : g(1) {} int g; };",
        'L l(4); printf("%d %d %d", l.late(), L::s(), n::k());',
        SOURCE,
        "int use() { L l(3); return l.late() + L::s() + n::k(); }",
        "int use() { L l; return 3; }",
    ),
    "inline_specialization_removed": Case(
        "template <class T> struct B { int g(T) { return 1; } }; "
        "template <> inline int B<int>::g(int) { return 2; }",
        "template <class T> struct B {};",
        'B<int> b; printf("%d", b.g(1));',
        SOURCE,
        "int use() { B<int> b; return b.g(1); }",
        "int use() { return 2; }",
    ),
    "inline_parameter_retyped": Case(
        "struct L { int m(int x) { return x; } };",
        "struct L { int m(const char *) { return 1; } };",
        'L l; printf("%d", l.m(7));',
        SOURCE,
        "int use(L *l) { return l->m(3); }",
        'int use(L *l) { return l->m(""); }',
    ),
    "extern_template_member_replaced": Case(
        "template <class T> struct L { int cmp(T a) { return a; } }; "
        "extern template struct L<int>;",
        "template <class T> struct L { int less(T a) { return a; } }; "
        "extern template struct L<int>;",
        'L<int> l; printf("%d", l.cmp(1));',
        BREAKS,
        "template struct L<int>;",
        "template struct L<int>;",
    ),
    "gnu_inline_removed": Case(
        "extern inline __attribute__((gnu_inline)) int q(int a) { return a; }",
        "int other();",
        'printf("%d", q(2));',
        BREAKS,
        "int q(int a) { return a; }",
        "int other() { return 1; }",
    ),
    "inline_without_a_body_removed": Case(
        "inline int q(int a);",
        "int other();",
        'printf("%d", q(2));',
        BREAKS,
        "int q(int a) { return a; } int use() { return q(1); }",
        "int other() { return 1; }",
    ),
    "out_of_line_member_removed": Case(
        "struct L { int m(int x); };",
        "struct L { int n(int x); };",
        'L l; printf("%d", l.m(7));',
        BREAKS,
        "int L::m(int x) { return x; }",
        "int L::n(int x) { return x; }",
    ),
    # -- a table the client may hold a copy of
    "virtual_appended_to_final_built_by_the_client": Case(
        "struct F final { virtual int a(); }; int use(F *f);",
        "struct F final { virtual int a(); virtual int b(); }; int use(F *f);",
        'F f; printf("%d", use(&f));',
        BREAKS,
        "int F::a() { return 1; } int use(F *f) { return f->a(); }",
        "int F::a() { return 1; } int F::b() { return 1; } "
        "int use(F *f) { int (F::*volatile m)() = &F::b; return (f->*m)(); }",
    ),
    "virtual_appended_to_final_built_by_the_library": Case(
        "struct F final { F(); virtual int a(); }; int use(F *f);",
        "struct F final { F(); virtual int a(); virtual int b(); }; int use(F *f);",
        'F f; printf("%d", use(&f));',
        RISK,
        "F::F() {} int F::a() { return 1; } int use(F *f) { return f->a(); }",
        "F::F() {} int F::a() { return 1; } int F::b() { return 1; } "
        "int use(F *f) { int (F::*volatile m)() = &F::b; return (f->*m)(); }",
    ),
    "c_inline_removed": Case(
        "inline int q(int a) { return a; }",
        "int other(void);",
        'printf("%d", q(2));',
        BREAKS,
        "extern inline int q(int a);",
        "int other(void) { return 1; }",
        lang="c",
    ),
}


def _compiler(case: Case) -> tuple[list[str], str]:
    if case.lang == "c":
        return ["gcc", "-std=c17", "-O0"], ".c"
    return ["g++", "-std=c++20", "-O0"], ".cpp"


def _library(directory: Path, case: Case, header: str, source: str) -> None:
    command, suffix = _compiler(case)
    directory.mkdir()
    (directory / "api.h").write_text(f"#pragma once\n{header}\nint anchor(void);\n")
    unit = directory / f"api{suffix}"
    unit.write_text(f'#include "api.h"\n{source}\nint anchor(void) {{ return 1; }}\n')
    library = str(directory / "liba.so")
    subprocess.run(
        [*command, "-w", "-shared", "-fPIC", str(unit), "-o", library], check=True
    )
    subprocess.run(["strip", library], check=True)


def _program(directory: Path, case: Case) -> Path | None:
    command, suffix = _compiler(case)
    unit = directory / f"client{suffix}"
    unit.write_text(
        '#include "api.h"\n#include <stdio.h>\n'
        f"int main(void) {{ anchor(); {case.client} return 0; }}\n"
    )
    program = directory / "client"
    done = subprocess.run(
        [*command, "-w", str(unit), "-L", str(directory), "-la", "-o", str(program)],
        capture_output=True,
        check=False,
    )
    return program if done.returncode == 0 else None


def _run(program: Path, library: Path) -> tuple[int, str]:
    done = subprocess.run(
        [str(program)],
        env={"LD_LIBRARY_PATH": str(library), "LD_BIND_NOW": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


def _verdict(root: Path, case: Case, frontend: str) -> tuple[str, list[str]]:
    config = root / "config.yml"
    standard = "c17" if case.lang == "c" else "c++20"
    config.write_text(
        f"compile:\n  lang: {case.lang}\n  std: {standard}\n  frontend: {frontend}\n"
    )
    done = subprocess.run(
        abicheck_command("compare")
        + [str(root / side / "liba.so") for side in ("old", "new")]
        + [f"-Hold={root / 'old/api.h'}", f"-Hnew={root / 'new/api.h'}"]
        + ["--config", str(config), "-o", "json=-"],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert done.stdout.startswith("{"), done.stderr
    report = json.loads(done.stdout)
    return report["verdict"], [
        f"{change['kind']} {change['symbol']}" for change in report["changes"]
    ]


@pytest.mark.parametrize(
    ("name", "frontend"),
    [(name, frontend) for name in CASES for frontend in ("castxml", "clang")],
)
def test_the_verdict_is_what_the_client_loses(
    tmp_path: Path, name: str, frontend: str
) -> None:
    case = CASES[name]
    old, new = tmp_path / "old", tmp_path / "new"
    _library(old, case, case.old, case.old_source)
    _library(new, case, case.new, case.new_source)
    program = _program(old, case)
    assert program is not None
    before = _run(program, old)
    assert before[0] == 0
    if _run(program, new) != before:
        lost = BREAKS
    elif _program(new, case) is None:
        lost = SOURCE
    else:
        lost = ""
    assert lost == (case.verdict if case.verdict in {BREAKS, SOURCE} else "")

    verdict, findings = _verdict(tmp_path, case, frontend)

    allowed = {QUIET: {"NO_CHANGE", QUIET}, RISK: {"NO_CHANGE", QUIET, RISK}}
    assert verdict in allowed.get(case.verdict, {case.verdict}), findings


_VALUES = ["0.5", "1.0 / 2", "0x1p-1", "0.25 + 0.25", "0.5000001", "-0.5"]


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("lang", "form"),
    [("c++", "constexpr double"), ("c++", "const float"), ("c", "static const double")],
)
def test_a_floating_constant_is_compared_by_value(
    tmp_path: Path, frontend: str, lang: str, form: str
) -> None:
    """One constant per spelling, all moved to the next spelling at once."""

    def header(shift: int) -> str:
        return " ".join(
            f"{form} k{i} = {_VALUES[(i + shift) % len(_VALUES)]};"
            for i in range(len(_VALUES))
        )

    prints = " ".join(f'printf("%a\\n", (double)k{i});' for i in range(len(_VALUES)))
    case = Case(header(0), header(1), prints, "", lang=lang)
    read = []
    for side, text in (("old", case.old), ("new", case.new)):
        _library(tmp_path / side, case, text, "")
        program = _program(tmp_path / side, case)
        assert program is not None
        read.append(_run(program, tmp_path / side)[1].split())
    moved = {f"k{i}" for i, (a, b) in enumerate(zip(*read, strict=True)) if a != b}
    assert 0 < len(moved) < len(_VALUES)

    _, findings = _verdict(tmp_path, case, frontend)

    assert {finding.split()[-1] for finding in findings} == moved, findings
