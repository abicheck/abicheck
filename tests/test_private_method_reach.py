# SPDX-License-Identifier: Apache-2.0
"""Removing an exported private member breaks exactly the clients whose own
code calls it.

The oracle is the dynamic linker: a client that uses everything the old header
offers is built against the old library and run against the new one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compile_context import CompileContext
from abicheck.model import AbiSnapshot
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

#: What the class and the header hold besides the private members ``g`` and
#: ``h``, and the client's statement that runs it. ``CALL`` is the call in the
#: old release and a constant in the new one.
CASES = {
    "no body": ("", "", ""),
    "declared friend": ("friend int peek(K &k);", "int peek(K &k);", "peek(k);"),
    "friend function of the consumer": ("friend int hook(K &k);", "", "hook(k);"),
    "friend class of the consumer": ("friend struct Plugin;", "", "Plugin::f(k);"),
    "friend class template": (
        "template <class T> friend struct Access;",
        "",
        "Access<int>::f(k);",
    ),
    "friend specialization": (
        "friend struct Hash<K>;",
        "",
        "Hash<K>::f(k);",
    ),
    "specialized member template": (
        "template <class T> int run(T n) { return 0; }",
        "",
        "k.run(1);",
    ),
    "using-declaration in a friend": (
        "friend struct D;",
        "struct D : K { USING };",
        "D d; d.g(1);",
    ),
    "default template argument": (
        "template <int (*F)(int) = POINTER> static int run() { return F(1); }",
        "",
        "K::run();",
    ),
    "body in an internal namespace": (
        "friend struct detail::Access;",
        "namespace detail { struct Access { static int f(K &k) "
        "{ return k.CALL; } }; }\n#define USE(k) detail::Access::f(k)",
        "USE(k);",
    ),
    "body that calls neither": ("int id(int n) const { return n; }", "", "k.id(1);"),
    "virtual body": ("virtual int id(int n) { return n; }", "", "k.id(1);"),
    "unevaluated": ("int size() { return sizeof(CALL); }", "", "k.size();"),
    "inline body": ("int run() { return CALL; }", "", "k.run();"),
    "body out of class": (
        "int run();",
        "inline int K::run() { return CALL; }",
        "k.run();",
    ),
    "constructor": ("K() : last(CALL) {}", "", ""),
    "member initializer": ("int more = CALL;", "", ""),
    "default argument": ("int id(int n = STATIC);", "", "k.id();"),
    "inline variable": ("static inline int seed = STATIC;", "", "(void)K::seed;"),
    "friend body": ("friend int peek(K &k) { return k.CALL; }", "", "peek(k);"),
    "friend out of class": (
        "friend int peek(K &k);",
        "inline int peek(K &k) { return k.CALL; }",
        "peek(k);",
    ),
    "friend class": (
        "friend struct F;",
        "struct F { static int peek(K &k) { return k.CALL; } };",
        "F::peek(k);",
    ),
    "member template": (
        "template <class T> T run(T n) { return n + CALL; }",
        "",
        "k.run(1);",
    ),
    "dependent call": (
        "template <class T> static int run(T &t) { return t.CALL; }",
        "",
        "K::run(k);",
    ),
    "lambda": ("int run() { return [this] { return CALL; }(); }", "", "k.run();"),
    "address": (
        "typedef int (K::*Ptr)(int); static Ptr ptr() { return ADDR; }",
        "",
        "K::ptr();",
    ),
    "body reached from a body": (
        "int run() { return step(); } private: int step() { return CALL; } public:",
        "",
        "k.run();",
    ),
}

#: What a consumer can define itself: a friend that the library only declares, or
#: a specialization.
CONSUMER = {
    "friend function of the consumer": "int hook(K &k) { return k.g(1); }",
    "friend class of the consumer": (
        "struct Plugin { static int f(K &k) { return k.g(1) + K::h(1); } };"
    ),
    "friend class template": (
        "template <> struct Access<int> { static int f(K &k) { return k.g(1); } };"
    ),
    "friend specialization": (
        "template <> struct Hash<K> { static int f(K &k) { return k.g(1); } };"
    ),
    "specialized member template": (
        "template <> int K::run<int>(int n) { return g(n); }"
    ),
}
_FORWARD = "class K;\ntemplate <class T> struct Hash;\ntemplate <class T> struct Access;\nnamespace detail { struct Access; }\n"


def _header(case: str, side: int) -> str:
    member, after, _ = CASES[case]
    private = "int g(int); static int h(int);" if side == 0 else ""
    text = (
        f"#pragma once\n{_FORWARD}class K {{ {private}\npublic: {member}\n"
        f"static int one(); int last; }};\n{after}\n"
    )
    call = ("g(1)", "one()")[side]
    return (
        text.replace("CALL", call)
        .replace("STATIC", ("h(2)", "3")[side])
        .replace("ADDR", ("&K::g", "0")[side])
        .replace("USING", ("using K::g;", "")[side])
        .replace("POINTER", ("&K::h", "nullptr")[side])
    )


def _source(case: str, side: int) -> str:
    text = '#include "api.h"\nint K::one() { return 1; }\n'
    if side == 0:
        text += "int K::g(int n) { return n; }\nint K::h(int n) { return n; }\n"
    if case == "declared friend":
        text += f"int peek(K &k) {{ return {('k.g(1)', '1')[side]}; }}\n"
    if "int id(int n = " in CASES[case][0]:
        text += "int K::id(int n) { return n; }\n"
    return text


def _run(command: list[str | Path], text: str = "", **kwargs: object) -> None:
    subprocess.run(command, input=text, text=True, check=True, **kwargs)  # type: ignore[call-overload]


@pytest.fixture(scope="module", params=sorted(CASES))
def built(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> tuple[list[Path], bool]:
    """Both releases, and whether the old client runs on the new library."""
    if not shutil.which("g++"):
        pytest.skip("needs g++")
    case = request.param
    root = tmp_path_factory.mktemp("lib")
    sides = [root / "old", root / "new"]
    for side, work in enumerate(sides):
        work.mkdir()
        (work / "api.h").write_text(_header(case, side))
        _run(
            ["g++", "-std=c++17", "-shared", "-fPIC", "-g0", "-xc++", "-"]
            + [f"-I{work}", "-Wl,-soname,libx.so", "-o", work / "libx.so"],
            _source(case, side),
        )
    use = CASES[case][2]
    _run(
        ["g++", "-std=c++17", "-O0", "-xc++", "-", f"-I{sides[0]}", f"-L{sides[0]}"]
        + ["-lx", "-Wl,-z,now", "-o", root / "client"],
        f'#include "api.h"\n{CONSUMER.get(case, "")}\nint main() {{ K k; {use} return k.one() - 1; }}\n',
    )
    codes = [
        subprocess.run(
            [root / "client"],
            env={**os.environ, "LD_LIBRARY_PATH": str(work)},
            capture_output=True,
        ).returncode
        for work in sides
    ]
    assert codes[0] == 0
    return sides, codes[1] == 0


def _dump(work: Path, backend: str) -> AbiSnapshot:
    driver = "clang++" if backend == "clang" else "g++"
    return run_dump(
        work / "libx.so",
        "elf",
        [work / "api.h"],
        version=work.name,
        lang="c++",
        lang_explicit=True,
        frontend=backend,
        compile=CompileContext(
            gcc_path=driver, frontend=backend, gcc_options="-std=c++17"
        ),
        public_headers=[work / "api.h"],
    )


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_private_removal_breaks_only_a_client_that_calls_it(
    built: tuple[list[Path], bool], backend: str
) -> None:
    if not shutil.which("clang++") or not shutil.which(backend):
        pytest.skip(f"needs {backend} and clang++")
    sides, runs = built
    result = compare(*(_dump(work, backend) for work in sides))
    removed = [c for c in result.changes if c.kind.value == "func_removed"]
    assert bool(removed) is not runs
    if runs:
        assert result.verdict.value in {"NO_CHANGE", "COMPATIBLE"}
        # Both removals stay in the audit list with the reason.
        recorded = {
            (c.symbol, c.surface_exclusion_reason)
            for c in result.out_of_surface_changes
            if c.kind.value == "func_removed"
        }
        assert recorded == {
            ("_ZN1K1gEi", "private-internal-unreachable"),
            ("_ZN1K1hEi", "private-internal-unreachable"),
        }
