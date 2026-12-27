# SPDX-License-Identifier: Apache-2.0
"""One template contract, two spellings; and the changes next to them.

The oracle is the compiler. A silent case is one whose client gives the same
assembly against either header, so both state one contract. Every other case has
a client that the new header refuses; where an exported function is also
involved, the two headers disagree about a type an old program already uses, and
the grade is a binary break. All cases share one library, in a namespace each:
the members of its many templates have the same bare names, so a checker that
keeps one member per name loses the others.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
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

SAME, SOURCE, BINARY = "compatible", "api_break", "breaking"


class Case(NamedTuple):
    old: str
    new: str
    client: str
    grade: str
    #: The kind that must state the break.
    kind: str | None = None
    #: Definitions the library itself carries.
    library: str = ""


T = "template <class T> "


def _member(old: str, new: str, client: str, grade: str = SAME, kind: str = "") -> Case:
    """A member of a class template that nothing instantiates."""
    return Case(
        f"{T}struct K {{ T v; {old} }};",
        f"{T}struct K {{ T v; {new} }};",
        client,
        grade,
        kind or None,
    )


def _used(case: Case) -> Case:
    """The same template, instantiated by an inline function of the header."""
    use = " inline int use(K<int> k) { return k.v; }"
    return case._replace(old=case.old + use, new=case.new + use)


def _constant(old: str, new: str, grade: str = SAME) -> Case:
    kind = "constant_changed" if grade != SAME else ""
    client = 'int c[K<int>::k]; static_assert(K<int>::k == 4, "");'
    return _member(
        f"static const int k = {old};",
        f"static const int k = {new};",
        client,
        grade,
        kind,
    )


_ARGUMENTS = "struct a1 {}; struct a2 { long pad[3]; }; template <class T, class U = %s> struct Bx { T v; U u; }; "


def _returned(old: str, new: str, *, was: str = "a1", now: str = "a2") -> Case:
    """An exported function that returns ``Bx``, whose default changed."""
    body = "%s f() { static char b[64]; return reinterpret_cast<%s &>(b); }"
    return Case(
        _ARGUMENTS % was + f"{old} f();",
        _ARGUMENTS % now + f"{new} f();",
        'static_assert(sizeof(f()) == 8, ""); static_assert(sizeof(Bx<int>) == 8, "");',
        BINARY,
        "func_return_changed",
        body,
    )


STATIC = _member(
    "static int cap() { return 1; }",
    "int cap() { return 1; }",
    "int c() { return K<int>::cap(); }",
    SOURCE,
    "func_static_changed",
)
STATIC_DATA = _member(
    "static int cnt;",
    "static long cnt;",
    "template <class T> int K<T>::cnt = 0; int *c() { return &K<int>::cnt; }",
    SOURCE,
    "var_type_changed",
)
RENAMED = _member(
    "T y; int n;",
    "T z; int n;",
    "int c(K<int> &k) { return k.y; }",
    SOURCE,
    "field_renamed",
)
ALIAS = "typedef int num; "

CASES = {
    # -- a constant's value, whatever expression states it
    "constant_shift": _constant("4", "1 << 2"),
    "constant_shift_used": _used(_constant("4", "1 << 2")),
    "constant_product": _constant("4", "2 * 2"),
    "constant_named": Case(
        f"enum {{ N = 2 }}; {T}struct K {{ T v; static const int k = 4; }};",
        f"enum {{ N = 2 }}; {T}struct K {{ T v; static const int k = N * 2; }};",
        "int c[K<int>::k];",
        SAME,
    ),
    "constant_from_sibling": _member(
        "static const int a = 2; static const int k = 4;",
        "static const int a = 2; static const int k = a * 2;",
        "int c[K<int>::k];",
    ),
    "constant_bool": _member(
        "static const bool k = true;",
        "static const bool k = !false;",
        "int c[K<int>::k ? 1 : 2];",
    ),
    "enumerator_expression": _member(
        "enum E { a = 4, b };", "enum E { a = 2 * 2, b };", "int c[K<int>::b];"
    ),
    "constant_other_value": _constant("4", "2 + 3", SOURCE),
    "constant_other_value_used": _used(_constant("4", "2 + 3", SOURCE)),
    # -- a member every caller compiles for itself
    "static_lost": STATIC,
    "static_lost_used": _used(STATIC),
    "static_data_type": STATIC_DATA,
    "static_data_type_used": _used(STATIC_DATA),
    "became_final": Case(
        f"{T}struct K {{ T v; }};",
        f"{T}struct K final {{ T v; }};",
        "struct C : K<int> {};",
        SOURCE,
        "type_became_final",
    ),
    "explicit_added": _member(
        "K(int);",
        "explicit K(int);",
        "void t(K<int>); void c() { t(1); }",
        SOURCE,
        "ctor_explicit_added",
    ),
    "enumerator_removed": _member(
        "enum E { a, b };",
        "enum E { a };",
        "int c = K<int>::b;",
        BINARY,
        "enum_member_removed",
    ),
    # -- a member's type or name
    "field_renamed": RENAMED,
    "field_renamed_used": _used(RENAMED),
    "fields_swapped": _member(
        "T x; int y;",
        "int y; T x;",
        "typedef char at[__builtin_offsetof(K<int>, x) == 4 ? 1 : -1];",
        BINARY,
        "type_field_offset_changed",
    ),
    "field_alias": Case(
        f"{ALIAS}{T}struct K {{ T x; int y; }};",
        f"{ALIAS}{T}struct K {{ T x; num y; }};",
        "int c(K<int> &k) { return k.y; }",
        SAME,
    ),
    "field_alias_inside_declarator": Case(
        f"{ALIAS}{T}struct K {{ T x; int y[4]; int *p; int (*g)(int); }};",
        f"{ALIAS}{T}struct K {{ T x; num y[4]; num *p; num (*g)(num); }};",
        "int c(K<int> &k) { return k.y[0] + *k.p + k.g(1); }",
        SAME,
    ),
    "field_other_type_through_alias": Case(
        f"typedef long num; {T}struct K {{ T x; int *p; }};",
        f"typedef long num; {T}struct K {{ T x; num *p; }};",
        "int *c(K<int> &k) { return k.p; }",
        BINARY,
        "type_field_type_changed",
    ),
    "signature_alias": Case(
        f"{ALIAS}{T}int h(T, int *);{T}struct K {{ int g(int) const {{ return 1; }} }};",
        f"{ALIAS}{T}num h(T, num *);{T}struct K {{ num g(num) const {{ return 1; }} }};",
        "int c(K<int> &k, int *p) { return h(1, p) + k.g(1); }",
        SAME,
    ),
    # -- a parameter's name
    "parameter_renamed": Case(
        f"{T}struct K {{ T v; static T s; T g(T, K<T> *); "
        "friend bool operator==(const K &, const K<T> &) { return true; } };",
        "template <class V> struct K { V v; static V s; V g(V, K<V> *); "
        "friend bool operator==(const K &, const K<V> &) { return true; } };",
        "bool c(K<int> &k) { return k == k; }",
        SAME,
    ),
    "friend_result": Case(
        f"{T}struct K {{ T v; friend T *at(K &k) {{ return &k.v; }} }};",
        f"{T}struct K {{ T v; friend T at(K &k) {{ return k.v; }} }};",
        "int *c(K<int> &k) { return at(k); }",
        SOURCE,
        "func_return_changed",
    ),
    "function_default_renamed": Case(
        "template <class A> struct If { typedef A type; }; "
        "template <class T, class U = typename If<T>::type> U h(T) { return U(); }",
        "template <class A> struct If { typedef A type; }; "
        "template <class V, class U = typename If<V>::type> U h(V) { return U(); }",
        "int c() { return h(1); }",
        SAME,
    ),
    "member_default_of_outer_renamed": Case(
        f"{T}struct K {{ template <class U, class X = T> X g(U) {{ return X(); }} }};",
        "template <class W> struct K { template <class U, class X = W> X g(U) "
        "{ return X(); } };",
        "int c(K<int> &k) { return k.g(1); }",
        SAME,
    ),
    # -- a template parameter
    "nested_template_parameter": Case(
        f"struct H {{ {T}struct In {{ T v; }}; }};",
        "struct H { template <class T, class U> struct In { T v; }; };",
        "H::In<int> c;",
        SOURCE,
        "mandatory_template_param_added",
    ),
    "default_alias": Case(
        f"{ALIAS}template <class T = int, class U = int *> struct D {{ T v; U u; }};",
        f"{ALIAS}template <class T = num, class U = num *> struct D {{ T v; U u; }};",
        "int c(D<> &d) { return d.v + *d.u; }",
        SAME,
    ),
    "default_alias_used": Case(
        f"{ALIAS}template <class T = int> struct D {{ T v; }}; int f(D<> *);",
        f"{ALIAS}template <class T = num> struct D {{ T v; }}; int f(D<> *);",
        "int c(D<> &d) { return f(&d); }",
        SAME,
        None,
        "int f(D<> *) { return 0; }",
    ),
    # -- the type an omitted argument stands for
    "returned_default": _returned("Bx<int>", "Bx<int>"),
    "returned_default_nested": _returned("Bx<Bx<int> >", "Bx<Bx<int> >")._replace(
        client='static_assert(sizeof(f().v) == 8, "");'
    ),
}
NAMESPACES = {name: f"ns{index:02}q" for index, name in enumerate(CASES)}


def _header(side: str) -> str:
    blocks = [
        f"namespace {NAMESPACES[name]} {{\n{getattr(case, side)}\n}}"
        for name, case in CASES.items()
    ]
    return "\n".join(["#pragma once", *blocks, "int anchor();", ""])


def _library() -> str:
    blocks = []
    for name, case in CASES.items():
        body = case.library
        if "%s" in body:
            returned = case.old.rpartition("; ")[2].removesuffix(" f();")
            body = body.replace("%s", returned)
        blocks.append(f"namespace {NAMESPACES[name]} {{ {body} }}")
    return "\n".join(['#include "lib.h"', *blocks, "int anchor() { return 0; }", ""])


@pytest.fixture(scope="module")
def libraries(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("patterns")
    for side in ("old", "new"):
        directory = root / side
        directory.mkdir()
        (directory / "lib.h").write_text(_header(side), encoding="utf-8")
        (directory / "lib.cpp").write_text(_library(), encoding="utf-8")
        subprocess.run(
            ["g++", "-std=c++17", "-g", "-Og", "-w", "-fPIC", "-shared"]
            + ["-Wl,-soname,libp.so", "lib.cpp", "-o", "libp.so"],
            cwd=directory,
            check=True,
            timeout=120,
        )
        subprocess.run(
            ["strip", "--strip-unneeded", "-o", "stripped.so", "libp.so"],
            cwd=directory,
            check=True,
            timeout=60,
        )
    return root


def _findings(root: Path, lane: str) -> dict[str, list[dict[str, str]]]:
    """``case -> findings`` of one comparison of the whole library."""
    library = "libp.so" if lane == "debug_info" else "stripped.so"
    report = root / f"{lane}.json"
    arguments = [str(root / "old" / library), str(root / "new" / library)]
    if lane != "debug_info":
        for side in ("old", "new"):
            arguments += ["--header", f"{side}={root / side / 'lib.h'}"]
        for setting in (f"frontend={lane}", "std=c++17", "lang=c++"):
            arguments += ["--set", f"compile.{setting}"]
    subprocess.run(
        [*abicheck_command(), "compare", *arguments, "-o", f"json={report}"],
        capture_output=True,
        env={**abicheck_env(), "XDG_CACHE_HOME": str(root / f"cache-{lane}")},
        timeout=300,
        check=False,
    )
    names = {namespace: name for name, namespace in NAMESPACES.items()}
    found: dict[str, list[dict[str, str]]] = defaultdict(list)
    for change in json.loads(report.read_text(encoding="utf-8"))["changes"]:
        if change["severity"] == "compatible":
            continue
        owner = re.search(r"ns\d\dq", json.dumps(change))
        found[names[owner.group()] if owner else ""].append(change)
    return found


@pytest.fixture(scope="module", params=["castxml", "clang", "debug_info"])
def lane(
    request: pytest.FixtureRequest, libraries: Path
) -> tuple[str, dict[str, list[dict[str, str]]]]:
    return request.param, _findings(libraries, request.param)


def test_every_finding_names_its_template(
    lane: tuple[str, dict[str, list[dict[str, str]]]],
) -> None:
    """A bare member name says nothing: every template here has such a member."""
    assert lane[1].get("", []) == []


@pytest.mark.parametrize("name", CASES)
def test_grade_follows_the_compiler(
    name: str, lane: tuple[str, dict[str, list[dict[str, str]]]]
) -> None:
    case, (evidence, findings) = CASES[name], lane
    if evidence == "debug_info" and case.grade != SAME and not case.library:
        pytest.skip("the library's debug information holds no such template")
    seen = findings.get(name, [])
    summary = [(c["kind"], c["severity"], c["symbol"]) for c in seen]
    if case.grade == SAME:
        assert summary == []
        return
    severities = {c["severity"] for c in seen}
    assert case.grade in severities, summary
    if case.grade == SOURCE:
        assert BINARY not in severities, summary
    if evidence != "debug_info":
        assert case.kind in {c["kind"] for c in seen}, summary
        stated = [entry for entry in summary if entry[0] == case.kind]
        assert len(stated) == 1, "one change, one finding"


def _assembly(directory: Path, header: str, client: str) -> str | None:
    (directory / "case.h").write_text(header, encoding="utf-8")
    (directory / "client.cpp").write_text(
        f'#include "case.h"\n{client}\n', encoding="utf-8"
    )
    result = subprocess.run(
        ["g++", "-std=c++17", "-w", "-S", "-o", "-", "client.cpp"],
        cwd=directory,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


@pytest.mark.parametrize("name", CASES)
def test_the_client_witnesses_the_grade(tmp_path: Path, name: str) -> None:
    case = CASES[name]
    before = _assembly(tmp_path, case.old, case.client)
    after = _assembly(tmp_path, case.new, case.client)
    assert before is not None
    assert after == (before if case.grade == SAME else None)
