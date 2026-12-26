# SPDX-License-Identifier: Apache-2.0
"""An overload with parameters that a call can leave out, judged by g++.

One class for each pair of parameter types, object shapes and ways to leave the
rest out. Clients call the old class with every kind of argument that it takes.
A finding that grades the pair as an API break must be right for all of them. A
pair for which any of them is ambiguous must have the finding.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

#: Every type, and an lvalue and a temporary that it accepts ("" for none).
_TYPES = {
    "int": ("object<int>()", "3"),
    "const int &": ("object<int>()", "3"),
    "int &": ("object<int>()", ""),
    "int &&": ("", "3"),
    "Num": ("object<int>()", "3"),
    "const Num &": ("object<int>()", "3"),
    "long": ("object<long>()", "3L"),
    "one::T": ("object<one::T>()", "one::T()"),
    "two::T": ("object<two::T>()", "two::T()"),
    "const one::T &": ("object<one::T>()", "one::T()"),
    "one::N": ("object<int>()", "3"),
    "two::N": ("object<double>()", "3.0"),
    "int *": ("object<int *>()", "(int *)0"),
    "const int *": ("object<const int *>()", "(const int *)0"),
    "Num *const &": ("object<int *>()", "(int *)0"),
}
_REST = {"default": ", int = 0", "ellipsis": ", ..."}
_SHAPES = {
    "plain": ("", "", "", ""),
    "static added": ("", "", "static ", ""),
    "const added": ("", "", "", " const"),
    "both static": ("static ", "", "static ", ""),
}
_CASES = [
    *((a, b, "default", "plain") for a, b in itertools.product(_TYPES, repeat=2)),
    *(
        (a, a, rest, shape)
        for a, rest, shape in itertools.product(("int", "int &"), _REST, _SHAPES)
        if (rest, shape) != ("default", "plain")
    ),
]
_PRELUDE = """\
#pragma once
typedef int Num;
namespace one { struct T { int v; }; typedef int N; }
namespace two { struct T { int v; }; typedef double N; }
"""
_CLIENT = '#include "api.h"\ntemplate <class T> T &object() { static T v; return v; }\n'


def _header(side: str) -> str:
    lines = [_PRELUDE]
    for at, (old, new, rest, shape) in enumerate(_CASES):
        before, after, added_before, added_after = _SHAPES[shape]
        members = f"{before}int f({old} v){after};"
        if side == "new":
            members += f" {added_before}int f({new} v{_REST[rest]}){added_after};"
        lines.append(f"struct K{at}q {{ int s; {members} }};")
    return "\n".join(lines) + "\n"


def _rejected(root: Path, side: str) -> tuple[set[int], set[int]]:
    """The cases of which some call and every call does not compile."""
    calls = [
        (at, f"object<K{at}q>().f({argument})")
        for at, case in enumerate(_CASES)
        for argument in _TYPES[case[0]]
        if argument
    ]
    text = _CLIENT + "".join(
        f"int use{n}() {{ return {call}; }}\n" for n, (_, call) in enumerate(calls)
    )
    run = subprocess.run(
        ["g++", "-w", "-fsyntax-only", "-fmax-errors=0", f"-I{root / side}"]
        + ["-xc++", "-"],
        input=text,
        text=True,
        capture_output=True,
    )
    first = _CLIENT.count("\n") + 1
    bad = {int(n) - first for n in re.findall(r"<stdin>:(\d+):\d+: error", run.stderr)}
    some = {at for n, (at, _) in enumerate(calls) if n in bad}
    return some, some - {at for n, (at, _) in enumerate(calls) if n not in bad}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("exact")
    for side in ("old", "new"):
        (root / side).mkdir()
        (root / side / "api.h").write_text(_header(side))
        source = ['#include "api.h"']
        for at, (old, new, rest, shape) in enumerate(_CASES):
            source.append(f"int K{at}q::f({old} v){_SHAPES[shape][1]} {{ return 1; }}")
            if side == "new":
                more = _REST[rest].replace(" = 0", "")
                source.append(
                    f"int K{at}q::f({new} v{more}){_SHAPES[shape][3]} {{ return 2; }}"
                )
        subprocess.run(
            ["g++", "-w", "-shared", "-fPIC", f"-I{root / side}", "-xc++", "-"]
            + ["-o", root / side / "libx.so"],
            input="\n".join(source) + "\n",
            text=True,
            check=True,
        )
    return root


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_tie_is_reported_as_the_compiler_sees_it(built: Path, backend: str) -> None:
    driver = {"castxml": "g++", "clang": "clang++"}[backend]
    if shutil.which(driver) is None or shutil.which(backend) is None:
        pytest.skip(f"needs {driver} and {backend}")
    assert _rejected(built, "old") == (set(), set())
    some, every = _rejected(built, "new")
    assert every and some - every
    context = CompileContext(gcc_path=driver, frontend=backend)
    old, new = (
        run_dump(
            built / side / "libx.so",
            "elf",
            [built / side / "api.h"],
            version=side,
            lang="c++",
            lang_explicit=True,
            frontend=backend,
            compile=context,
            public_headers=[built / side / "api.h"],
        )
        for side in ("old", "new")
    )
    graded: dict[int, Verdict | None] = {}
    for change in compare(old, new).changes:
        if change.kind is ChangeKind.OVERLOAD_AMBIGUITY_INTRODUCED:
            at = int(re.search(r"K(\d+)q", change.symbol)[1])
            graded[at] = change.effective_verdict
    breaks = {at for at, verdict in graded.items() if verdict is Verdict.API_BREAK}
    assert {_CASES[at] for at in some - graded.keys()} == set()
    assert {_CASES[at] for at in breaks - every} == set()
    assert {_CASES[at] for at in every - breaks} == set()
    assert {_CASES[at] for at in graded.keys() - some} == set()
