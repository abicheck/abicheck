# SPDX-License-Identifier: Apache-2.0
"""A template edit may be called safe only when every measured client is safe.

A client built against the old header and library runs with the new library,
and is built again against the new header. The two runs decide the bounds:

* the old program prints something else, crashes or does not start: BREAKING;
* the new header rejects the source: at least API_BREAK;
* neither, for a control: no API or ABI break.

The checker sees the stripped libraries and the headers, with both backends.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env
from tests.test_source_names_integration import build, pytestmark as _TOOLS

pytestmark = [pytest.mark.integration, *_TOOLS]

_ORDER = ["NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK", "BREAKING"]


@dataclass(frozen=True)
class Case:
    old: str
    new: str
    #: Statements that set ``int r``.
    client: str
    old_source: str = ""
    new_source: str = ""
    #: Both programs work, and no other client can tell either.
    control: bool = False
    std: str = "c++17"


_KEPT = "extern template struct A<int>;"
_BOX = "template <class T> struct A { %s int get() const; };\n"
_PLAIN = _BOX % "T a; int b;"
_USE = "A<int> v; v.a = 3; v.b = 4; r = v.get();"


def dropped(old: str, new: str, *, reads: str = "a", **more: object) -> Case:
    """The new header has no ``extern template`` of its own any more, and the
    library still defines the instance's member."""
    source = (
        f"template <class T> int A<T>::get() const {{ return {reads}; }}\n"
        "template struct A<int>;"
    )
    case = Case(old + _KEPT, new, _USE, source, source)
    return replace(case, **more)  # type: ignore[arg-type]


_BASES = "struct One { int x; }; struct Three { int x, y, z; };\n"
_DERIVED = _BASES + (
    "template <class T> struct A : %s { T a; int b; int get() const; };\n"
)
_ARRAY = _BOX % "T a; int c[N]; int b;"
_TRAIT = "template <class T> struct Tr { typedef %s V; };\n" + (
    _BOX % "typename Tr<T>::V a; int b;"
)

LAYOUTS = {
    "control": dropped(_PLAIN, _PLAIN, control=True),
    "control_new_member": dropped(
        _PLAIN, _BOX % "T a; int b; int more() const { return 1; }", control=True
    ),
    "control_std_member": dropped(
        "#include <vector>\n" + _BOX % "T a; int b; std::vector<T> c;",
        "#include <vector>\n" + _BOX % "T a; int b; std::vector<T> c;",
        control=True,
    ),
    "fields_swapped": dropped(_PLAIN, _BOX % "int b; T a;"),
    "aligned_member": dropped(_PLAIN, _BOX % "int c; alignas(16) T a; int b;"),
    "base": dropped(_DERIVED % "One", _DERIVED % "Three"),
    "virtual_base": dropped(_DERIVED % "One", _DERIVED % "virtual One"),
    "virtual_member": dropped(
        _PLAIN, "template <class T> struct A { T a; int b; virtual int get() const; };"
    ),
    "bit_width": dropped(
        _BOX % "T a; int b : 4; int c : 4;",
        _BOX % "T a; int b : 8; int c : 4;",
        reads="c",
        client="A<int> v; v.a = 3; v.b = 4; v.c = 1; r = v.get();",
    ),
    "array_bound": dropped(
        "enum { N = 2 };\n" + _ARRAY, "enum { N = 5 };\n" + _ARRAY, reads="b"
    ),
    "macro_bound": dropped(
        "#define N 2\n" + _ARRAY, "#define N 5\n" + _ARRAY, reads="b"
    ),
    "dependent_name": dropped(_TRAIT % "int", _TRAIT % "long", reads="b"),
    "member_record": dropped(
        "struct I { int q; };\n" + _BOX % "I i; T a; int b;",
        "struct I { int q, w; };\n" + _BOX % "I i; T a; int b;",
    ),
    "packed": dropped(
        _BOX % "char c; T a; int b;",
        (_BOX % "char c; T a; int b;").replace(
            "struct A", "struct __attribute__((packed)) A"
        ),
    ),
    "pragma_pack": dropped(
        _BOX % "char c; T a; int b;",
        f"#pragma pack(push, 1)\n{_BOX % 'char c; T a; int b;'}#pragma pack(pop)\n",
    ),
}

_TWO = (
    "template <class T> struct A { T a; int b; };\n"
    "template <class T> struct B { int b; T a; };\n"
)
_MAKE = "V<int> f() { V<int> v; v.a = 3; v.b = 4; return v; }"


def retargeted(old: str, new: str, uses: str, client: str, *sources: str) -> Case:
    alias = "template <class T> using V = %s;\n"
    return Case(
        f"{_TWO}{alias % old}{uses}",
        f"{_TWO}{alias % new}{uses}",
        client,
        sources[0],
        sources[-1],
    )


ALIASES = {
    "returned_pointer": retargeted(
        "T *",
        "T",
        "V<int> f();",
        "r = *f();",
        "static int g = 3; int *f() { return &g; }",
        "int f() { return 3; }",
    ),
    "returned_class": retargeted("A<T>", "B<T>", "V<int> f();", "r = f().a;", _MAKE),
    "through_a_typedef": retargeted(
        "A<T>", "B<T>", "typedef V<int> W; W f();", "r = f().a;", _MAKE
    ),
    "extern_c_parameter": retargeted(
        "A<T>",
        "B<T>",
        'extern "C" int f(V<int> *);',
        "V<int> v; v.a = 3; v.b = 4; r = f(&v);",
        "int f(V<int> *v) { return v->a; }",
    ),
    "returned_by_a_member": retargeted(
        "float",
        "int",
        "struct S { V<int> m(); };",
        "r = (int)S().m();",
        "V<int> S::m() { return 3; }",
    ),
    "unused": retargeted(
        "T *", "const T *", "", "int x = 1; V<int> p = &x; *p = 2; r = x;", ""
    ),
}


def function(old: str, new: str, client: str, *, control: bool = False) -> Case:
    return Case(
        f"template <{old} {{ return 1; }}\n",
        f"template <{new} {{ return 1; }}\n",
        client,
        control=control,
    )


FUNCTIONS = {
    "one_type_for_both": function(
        "class A> int f(A a, A b)", "class A, class... R> int f(A a, R... r)",
        "r = f(1L, {});",
    ),
    "one_type_for_all": function(
        "class A> int f(A *, A *)", "class... A> int f(A *...)",
        "int x; r = f<int>(&x, 0);",
    ),
    "default_argument": function(
        "class A, class B = int> int f(A, B)", "class A, class... B> int f(A, B...)",
        "r = f(1L, {});",
    ),
    "address": function(
        "class A> int f(A)", "class A> int f(A, A = A(2))", "int (*p)(int) = f<int>; r = p(1);",
    ),
    "control_pack": function(
        "class A, class B> int f(int, A, B)", "class... A> int f(int, A...)",
        "r = f<int, char>(1, 2, 3);", control=True,
    ),
    "control_default": function(
        "class A> int f(A)", "class A> int f(A = A())", "r = f(1);", control=True,
    ),
}  # fmt: skip

_BOUND = (
    "template <class T> concept S = %s;\n"
    "template <S T> int f(T) { return (int)sizeof(T); }\n"
)


def bound(old: str, new: str, *, control: bool = False) -> Case:
    client = "r = f(1);" if control else "r = f(1.0);"
    return Case(_BOUND % old, _BOUND % new, client, control=control, std="c++20")


CONSTRAINTS = {
    "control_strict_bound": bound("sizeof(T) < 5", "sizeof(T) <= 4", control=True),
    "control_mirrored": bound("8 >= sizeof(T)", "sizeof(T) < 9", control=True),
    "control_alignment": bound("alignof(T) < 8", "alignof(T) <= 4", control=True),
    "narrower": bound("sizeof(T) <= 8", "sizeof(T) < 8"),
}

CASES = {**LAYOUTS, **ALIASES, **FUNCTIONS, **CONSTRAINTS}


def _client(directory: Path, case: Case) -> bool:
    (directory / "client.cpp").write_text(
        '#include <cstdio>\n#include "api.h"\n'
        f'int main() {{ int r = 0; {case.client} std::printf("%d\\n", r); }}\n'
    )
    done = subprocess.run(
        ["g++", f"-std={case.std}", "client.cpp", "-o", "client", "./liba.so"],
        cwd=directory,
        capture_output=True,
        check=False,
    )
    return done.returncode == 0


def _run(directory: Path, library: Path) -> str:
    """What the client of *directory* prints with *library*'s ``./liba.so``."""
    done = subprocess.run(
        [str(directory / "client")],
        cwd=library,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    return f"{done.returncode} {done.stdout}"


def _required(root: Path, case: Case) -> str:
    """The weakest verdict the measured clients allow."""
    old, new = root / "old", root / "new"
    assert _client(old, case)
    expected = _run(old, old)
    if _run(old, new) != expected:
        return "BREAKING"
    if not _client(new, case):
        return "API_BREAK"
    assert _run(new, new) == expected
    return "NO_CHANGE"


def _verdict(root: Path, frontend: str, std: str) -> tuple[str, list[str]]:
    config = root / f"{frontend}.yml"
    config.write_text(f"compile:\n  std: {std}\n  frontend: {frontend}\n")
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
    return report["verdict"], [c["kind"] for c in report["changes"]]


def _build_sides(root: Path, case: Case) -> None:
    for side in ("old", "new"):
        (root / side).mkdir()
        (root / side / "api.h").write_text(f"#pragma once\n{getattr(case, side)}\n")
        source = getattr(case, f"{side}_source")
        build(
            root / side, f"int anchor() {{ return 1; }}\n{source}", f"-std={case.std}"
        )


@pytest.mark.parametrize("name", CASES)
def test_a_measured_client_bounds_the_verdict(tmp_path: Path, name: str) -> None:
    case = CASES[name]
    _build_sides(tmp_path, case)
    required = _required(tmp_path, case)
    assert (required == "NO_CHANGE") is case.control, required

    for frontend in ("castxml", "clang"):
        verdict, kinds = _verdict(tmp_path, frontend, case.std)
        if case.control:
            assert _ORDER.index(verdict) <= _ORDER.index("COMPATIBLE_WITH_RISK"), kinds
        else:
            assert _ORDER.index(verdict) >= _ORDER.index(required), (frontend, kinds)


# -- an addition a rebuilt client selects instead of what it used

_CLASS = "#include <initializer_list>\n%sstruct A { int n; A(int a, int b) : n(a + b) {} %s };\n"
_TEMPLATED = "template <class T> "
_SIZE = "n((int)l.size()) {}"


def added(
    old: str, new: str, client: str, source: str = "", *, control: bool = False
) -> Case:
    return Case(old, old + new, client, new_source=source, control=control)


def listed(old: str, new: str, *, template: str = "", control: bool = False) -> Case:
    client = f"A{'<int>' if template else ''} a{{3, 4}}; r = a.n;"
    return Case(
        _CLASS % (template, old),
        _CLASS % (template, old + new),
        client,
        control=control,
    )


SELECTIONS = {
    "function": ("function_template_specialization_added", added(
        "template <class T> int f(T) { return 1; }\n",
        "template <> int f<int>(int);", "r = f(1);",
        "template <> int f<int>(int) { return 2; }",
    )),
    "function_defined_later": ("function_template_specialization_added", added(
        "template <class T> int f(T);\ntemplate <class T> int f(T) { return 1; }\n",
        "template <> inline int f(int) { return 2; }", "r = f(1);",
    )),
    "member_of_a_class_template": ("function_template_specialization_added", added(
        "template <class T> struct A { int g() const { return 1; } };\n",
        "template <> inline int A<int>::g() const { return 2; }",
        "A<int> a; r = a.g();",
    )),
    "member_template": ("function_template_specialization_added", added(
        "struct S { template <class T> int g(T) { return 1; } };\n",
        "template <> inline int S::g<int>(int) { return 2; }", "S s; r = s.g(1);",
    )),
    # No client could instantiate a template it cannot see defined.
    "control_function_only_declared": ("function_template_specialization_added", added(
        "template <class T> int f(T);\ntemplate <> inline int f(int) { return 1; }\n",
        "template <> inline int f(char) { return 2; }", "r = f(1);", control=True,
    )),
    "list": ("initializer_list_constructor_added", listed("", f"A(std::initializer_list<int> l) : {_SIZE}")),
    "list_by_reference": ("initializer_list_constructor_added", listed(
        "typedef std::initializer_list<int> L;", f"A(const L &l, int = 1) : {_SIZE}",
    )),
    "list_of_a_class_template": ("initializer_list_constructor_added", listed(
        "typedef std::initializer_list<T> L;", f"A(L l) : {_SIZE}",
        template=_TEMPLATED,
    )),
    "private_list": ("initializer_list_constructor_added", listed(
        "", f"private: A(std::initializer_list<int> l) : {_SIZE}",
    )),
    "control_list_and_more": ("initializer_list_constructor_added", listed(
        "", f"A(std::initializer_list<int> l, char *) : {_SIZE}", control=True,
    )),
    "control_no_old_braces": ("initializer_list_constructor_added", Case(
        "#include <initializer_list>\nstruct A { int n; A() : n(3) {} };",
        "#include <initializer_list>\nstruct A { int n; A() : n(3) {} "
        f"A(std::initializer_list<int> l) : {_SIZE} }};",
        "A a{}; r = a.n;", control=True,
    )),
}  # fmt: skip


@pytest.mark.parametrize("name", SELECTIONS)
def test_a_rebuilt_client_that_selects_an_addition_is_told(
    tmp_path: Path, name: str
) -> None:
    kind, case = SELECTIONS[name]
    old, new = tmp_path / "old", tmp_path / "new"
    _build_sides(tmp_path, case)
    assert _client(old, case)
    before = _run(old, old)
    assert _run(old, new) == before
    rebuilt = _client(new, case) and _run(new, new)
    assert (rebuilt == before) is case.control

    for frontend in ("castxml", "clang"):
        verdict, kinds = _verdict(tmp_path, frontend, case.std)
        assert (kind in kinds) is not case.control, (frontend, kinds)
        assert _ORDER.index(verdict) <= _ORDER.index("COMPATIBLE_WITH_RISK"), kinds
