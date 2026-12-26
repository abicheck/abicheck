# SPDX-License-Identifier: Apache-2.0
"""A result that became ``const`` or stopped being it.

The oracle is two clients that do the same with every type: one binds ``T &&``
to the result, one passes the result to ``pick(T &&)`` and ``pick(const T &)``.
They are compiled against each header and run with each library. ``const``
matters for a class only, so every class has a scalar beside it.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.compile_context import CompileContext
from abicheck.model import AbiSnapshot
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
    pytest.mark.skipif(not shutil.which("g++"), reason="needs g++"),
]

_DECLARED = """#pragma once
namespace n { struct R { int v; }; enum E { zero }; template<class T> struct V { T v; }; }
typedef n::R Alias; typedef int Num; typedef int *Ptr;
"""
#: The spelling of the result, and a value of it.
_TYPES = {
    "class": ("n::R", "n::R{1}"),
    "alias of a class": ("Alias", "Alias{1}"),
    "specialization": ("n::V<int>", "n::V<int>{1}"),
    "standard string": ("std::string", 'std::string("a")'),
    "arithmetic": ("int", "1"),
    "alias of arithmetic": ("Num", "1"),
    "enumeration": ("n::E", "n::zero"),
    "pointer": ("Ptr", "nullptr"),
}
_PRELUDE = """#include "api.h"
#include <type_traits>
using T = std::remove_cv_t<decltype(CALL)>;
int pick(T &&) { return 1; }
int pick(const T &) { return 2; }
"""
_CLIENTS = {
    "binds": "int main() { T &&r = CALL; (void)r; return 0; }",
    "picks": "int main() { return pick(CALL); }",
}
_SHAPES = {
    "free function": ("{} make();", "{} make() {{ return {}; }}", "make()"),
    "member": (
        "struct K {{ {} make(); }};",
        "{} K::make() {{ return {}; }}",
        "K().make()",
    ),
}


def _library(root: Path, shape: str, result: str, value: str) -> None:
    root.mkdir()
    declaration, definition, _ = _SHAPES[shape]
    include = "#include <string>\n" if "std::" in result else ""
    (root / "api.h").write_text(_DECLARED + include + declaration.format(result) + "\n")
    subprocess.run(
        ["g++", "-w", "-shared", "-fPIC", f"-I{root}", "-xc++", "-"]
        + ["-o", root / "libx.so"],
        input=f'#include "api.h"\n{definition.format(result, value)}\n',
        text=True,
        check=True,
    )


def _client(root: Path, text: str, call: str) -> int | None:
    """The client's exit status, or ``None`` when it does not compile."""
    built = subprocess.run(
        ["g++", "-w", f"-I{root}", "-xc++", "-", f"-L{root}", "-lx"]
        + [f"-Wl,-rpath,{root}", "-o", root / "client"],
        input=(_PRELUDE + text).replace("CALL", call),
        text=True,
        capture_output=True,
    )
    if built.returncode:
        assert "undefined reference" not in built.stderr
        return None
    return subprocess.run([root / "client"]).returncode


def _snapshot(root: Path, backend: str) -> AbiSnapshot:
    return run_dump(
        root / "libx.so",
        "elf",
        [root / "api.h"],
        version=root.name,
        lang="c++",
        lang_explicit=True,
        frontend=backend,
        compile=CompileContext(
            gcc_path="clang++" if backend == "clang" else "g++", frontend=backend
        ),
        public_headers=[root / "api.h"],
    )


@pytest.mark.parametrize("gains", [True, False], ids=["gains", "loses"])
@pytest.mark.parametrize(
    ("name", "shape"),
    [
        (name, shape)
        for name in _TYPES
        for shape in _SHAPES
        # <string> takes a header backend most of the time of this file.
        if name != "standard string" or shape == "member"
    ],
)
def test_a_result_const_counts_as_far_as_a_client_sees_it(
    name: str, shape: str, gains: bool, tmp_path: Path
) -> None:
    result, value = _TYPES[name]
    old, new = tmp_path / "old", tmp_path / "new"
    _library(old, shape, result if gains else f"const {result}", value)
    _library(new, shape, f"const {result}" if gains else result, value)
    call = _SHAPES[shape][2]
    answers = {
        client: (_client(old, text, call), _client(new, text, call))
        for client, text in _CLIENTS.items()
    }
    working = [pair for pair in answers.values() if pair[0] is not None]
    if any(after is None for _, after in working):
        expected = {Verdict.API_BREAK}
    elif any(before != after for before, after in working):
        expected = {Verdict.COMPATIBLE_WITH_RISK}
    else:
        expected = {Verdict.NO_CHANGE, Verdict.COMPATIBLE}
    is_class = name in (
        "class",
        "alias of a class",
        "specialization",
        "standard string",
    )
    assert (Verdict.NO_CHANGE not in expected) == is_class, answers
    backends = [
        backend
        for backend, driver in (("castxml", "g++"), ("clang", "clang++"))
        if shutil.which(backend) and shutil.which(driver)
    ]
    if not backends:
        pytest.skip("needs a header backend and its compiler")
    for backend in backends:
        result_ = compare(_snapshot(old, backend), _snapshot(new, backend))
        assert result_.verdict in expected, (backend, answers, result_.changes)


@pytest.mark.parametrize(
    ("backend", "driver"), [("castxml", "g++"), ("clang", "clang++")]
)
def test_a_template_member_that_loses_const(
    backend: str, driver: str, tmp_path: Path
) -> None:
    call = "K<n::R>().make()"
    roots = []
    for side, result in (("old", "const T"), ("new", "T")):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(
            _DECLARED
            + f"template<class T> struct K {{ {result} make() {{ return T(); }} }};\n"
            "int other();\n"
        )
        subprocess.run(
            ["g++", "-w", "-shared", "-fPIC", f"-I{root}", "-xc++", "-"]
            + ["-o", root / "libx.so"],
            input='#include "api.h"\nint other() { return 1; }\n',
            text=True,
            check=True,
        )
        roots.append(root)
    assert [_client(root, _CLIENTS["picks"], call) for root in roots] == [2, 1]
    if not (shutil.which(backend) and shutil.which(driver)):
        pytest.skip(f"needs {backend} and {driver}")
    result = compare(*(_snapshot(root, backend) for root in roots))
    assert result.verdict is Verdict.COMPATIBLE_WITH_RISK, result.changes
