# SPDX-License-Identifier: Apache-2.0
"""Edits of consteval, literal operators, assertions and function objects, each
graded by what g++ does with a client of the old header."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind as K, Verdict, compare
from abicheck.dumper import dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(platform.system() != "Linux", reason="ELF"),
]

LAM = 'long long operator""_lam(unsigned long long v);\n'
LAM_BODY = 'long long operator""_lam(unsigned long long v) { return (long long)v; }\n'
BOX = "template <class T> struct Box {{ {} T v; }};\n"
SMALL = 'static_assert(sizeof(T) <= 4, "large");'

# old header, new header, old source, new source, client, kind or None, verdict
CASES = {
    "consteval": (
        "constexpr int f(int v) { return v; }",
        "consteval int f(int v) { return v; }",
        "",
        "",
        "int g(int v) { return f(v); }",
        K.FUNC_BECAME_CONSTEVAL,
        Verdict.API_BREAK,
    ),
    "consteval_member": (
        "struct S { constexpr int f(int v) const { return v; } };",
        "struct S { consteval int f(int v) const { return v; } };",
        "",
        "",
        "int g(S s, int v) { return s.f(v); }",
        K.FUNC_BECAME_CONSTEVAL,
        Verdict.API_BREAK,
    ),
    "consteval_in_namespace_lost": (
        "namespace n { consteval int f(int v) { return v; } }",
        "namespace n { constexpr int f(int v) { return v; } }",
        "",
        "",
        "int g() { return n::f(1); }",
        None,
        Verdict.NO_CHANGE,
    ),
    "literal_added": (
        LAM,
        LAM + 'int operator""_two(const char *s, decltype(sizeof 0) n);\n',
        LAM_BODY,
        LAM_BODY
        + 'int operator""_two(const char *, decltype(sizeof 0) n) { return (int)n; }',
        "long long g() { return 1_lam; }",
        K.FUNC_ADDED,
        Verdict.COMPATIBLE,
    ),
    "literal_in_namespace_removed": (
        "namespace n { " + LAM + "}\nint keep();",
        "int keep();",
        "namespace n { " + LAM_BODY + "}\nint keep() { return 0; }",
        "int keep() { return 0; }",
        "using namespace n; long long g() { return 1_lam; }",
        K.FUNC_REMOVED,
        Verdict.BREAKING,
    ),
    "assertion_added": (
        BOX.format(""),
        BOX.format(SMALL),
        "",
        "",
        "Box<double> g;",
        K.STATIC_ASSERT_CHANGED,
        Verdict.API_BREAK,
    ),
    "assertion_removed": (
        BOX.format(SMALL),
        BOX.format(""),
        "",
        "",
        "Box<int> g;",
        K.STATIC_ASSERT_CHANGED,
        Verdict.COMPATIBLE,
    ),
    "inline_function_became_object": (
        "inline int f(int v) { return v; }",
        "struct F { int operator()(int v) const { return v; } };\ninline constexpr F f{};",
        "",
        "",
        "int (*g)(int) = f;",
        K.CPO_KIND_CHANGED,
        Verdict.API_BREAK,
    ),
    "exported_function_became_object": (
        "int f(int v);",
        "struct F { int operator()(int v) const { return v; } };\ninline constexpr F f{};",
        "int f(int v) { return v; }",
        "",
        "int (*g)(int) = f;",
        K.CPO_KIND_CHANGED,
        Verdict.BREAKING,
    ),
}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", CASES)
def test_a_client_meets_the_grade(tmp_path: Path, backend: str, case: str) -> None:
    if not all(map(shutil.which, (backend, "g++", "clang++"))):
        pytest.skip("missing native frontend or compiler")
    old, new, old_source, new_source, client, kind, verdict = CASES[case]
    snapshots, accepted = [], []
    for side, header, source in (("o", old, old_source), ("n", new, new_source)):
        root = tmp_path / side
        root.mkdir()
        path = root / "api.hpp"
        path.write_text(f"#pragma once\n{header}\n")
        cc = ["g++", "-std=c++20", "-xc++", "-I", str(root)]
        text = f'#include "api.hpp"\nint anchor() {{ return 0; }}\n{source}\n'
        lib = root / "liba.so"
        cmd = [*cc, "-shared", "-fPIC", "-", "-o", str(lib)]
        subprocess.run(cmd, input=text, text=True, check=True)
        use = subprocess.run(
            [*cc, "-fsyntax-only", "-"],
            input=f'#include "api.hpp"\n{client}\n',
            text=True,
            capture_output=True,
        )
        accepted.append(use.returncode == 0)
        snapshots.append(
            dump(
                lib,
                [path],
                compiler="c++",
                header_backend=backend,
                gcc_options="-std=c++20",
                public_headers=[path],
                version=side,
            )
        )
    result = compare(*snapshots)
    assert accepted == [True, verdict not in (Verdict.API_BREAK, Verdict.BREAKING)]
    # The anchor is exported and declared nowhere: a standing note, no change.
    assert result.verdict == verdict
    assert kind is None or kind in {c.kind for c in result.changes}
