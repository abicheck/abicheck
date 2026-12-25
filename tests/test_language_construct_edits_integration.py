# SPDX-License-Identifier: Apache-2.0
"""Edits of consteval, literal operators, assertions and function objects, each
graded by what g++ does with a client of the old header."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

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
        ChangeKind.FUNC_BECAME_CONSTEVAL,
        Verdict.API_BREAK,
    ),
    "consteval_member": (
        "struct S { constexpr int f(int v) const { return v; } };",
        "struct S { consteval int f(int v) const { return v; } };",
        "",
        "",
        "int g(S s, int v) { return s.f(v); }",
        ChangeKind.FUNC_BECAME_CONSTEVAL,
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
        ChangeKind.FUNC_ADDED,
        Verdict.COMPATIBLE,
    ),
    "literal_in_namespace_removed": (
        "namespace n { " + LAM + "}\nint keep();",
        "int keep();",
        "namespace n { " + LAM_BODY + "}\nint keep() { return 0; }",
        "int keep() { return 0; }",
        "using namespace n; long long g() { return 1_lam; }",
        ChangeKind.FUNC_REMOVED,
        Verdict.BREAKING,
    ),
    "assertion_added": (
        BOX.format(""),
        BOX.format(SMALL),
        "",
        "",
        "Box<double> g;",
        ChangeKind.STATIC_ASSERT_CHANGED,
        Verdict.API_BREAK,
    ),
    "assertion_removed": (
        BOX.format(SMALL),
        BOX.format(""),
        "",
        "",
        "Box<int> g;",
        ChangeKind.STATIC_ASSERT_CHANGED,
        Verdict.COMPATIBLE,
    ),
    "inline_function_became_object": (
        "inline int f(int v) { return v; }",
        "struct F { int operator()(int v) const { return v; } };\ninline constexpr F f{};",
        "",
        "",
        "int (*g)(int) = f;",
        ChangeKind.CPO_KIND_CHANGED,
        Verdict.API_BREAK,
    ),
    # A frontend that resolves the typedef spells the callback with the tag.
    "handle_tag_renamed_behind_a_callback": (
        "typedef struct Dev_struct Dev; typedef int (*Close)(const Dev *d, int v);",
        "typedef struct Dev Dev; typedef int (*Close)(const Dev *d, int v);",
        "",
        "",
        "Dev *g; struct Dev_struct *h = g;",
        ChangeKind.TYPEDEF_BASE_CHANGED,
        Verdict.API_BREAK,
    ),
    "reserved_words_put_to_use": (
        "struct C { long type; void *pdummy[6]; };",
        "struct C { long type; void *specs; unsigned long n; void *pdummy[4]; };",
        "",
        "",
        "C g;",
        ChangeKind.USED_RESERVED_FIELD,
        Verdict.COMPATIBLE,
    ),
    "exported_function_became_object": (
        "int f(int v);",
        "struct F { int operator()(int v) const { return v; } };\ninline constexpr F f{};",
        "int f(int v) { return v; }",
        "",
        "int (*g)(int) = f;",
        ChangeKind.CPO_KIND_CHANGED,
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
            run_dump(
                lib,
                "elf",
                [path],
                public_headers=[path],
                version=side,
                lang="c++",
                lang_explicit=True,
                frontend=backend,
                compile=CompileContext(gcc_options="-std=c++20"),
            )
        )
    result = compare(*snapshots)
    assert accepted == [True, verdict not in (Verdict.API_BREAK, Verdict.BREAKING)]
    # The anchor is exported and declared nowhere: a standing note, no change.
    assert result.verdict == verdict
    assert kind is None or kind in {c.kind for c in result.changes}
