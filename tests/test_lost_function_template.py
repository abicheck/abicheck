# SPDX-License-Identifier: Apache-2.0
"""A function template that becomes an ordinary function is a source break.

``o.same<int>(3)`` names only a template ([temp.arg.explicit]). The oracle is
g++: it compiles one client that spells the argument against both headers. Both
header backends must agree with it.
"""

from __future__ import annotations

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

_T = "template <class T> int same(T v) { return (int)v + 1; }"
#: The old and the new members of ``class K`` (or, without a class, the
#: header), and the client's expression.
CASES = {
    "ordinary member": (_T, "int same(int v);", "K().same<int>(3)"),
    "inline member": (_T, "int same(int v) { return v; }", "K().same<int>(3)"),
    "const member": (
        "template <class T> T same(T v) const { return v; }",
        "int same(int v) const;",
        "K().same<int>(3)",
    ),
    "static member": (
        "template <class T> static T same(T v) { return v; }",
        "static int same(int v);",
        "K::same<int>(3)",
    ),
    "beside an overload": (
        f"{_T} int same(int v);",
        "int same(int v);",
        "K().same<int>(3)",
    ),
    "two parameters": (
        "template <class R, class T> R same(T v) { return v; }",
        "int same(int v);",
        "K().same<int>(3)",
    ),
    "removed": (_T, "int other(int v);", "K().same<int>(3)"),
    "kept beside an overload": (_T, f"{_T} int same(int v);", "K().same<int>(3)"),
    "parameter renamed": (
        _T,
        "template <class U> int same(U v) { return (int)v + 1; }",
        "K().same<int>(3)",
    ),
}
_SHAPES = {
    "class": "class K {{ public: {0} int seed; }};",
    "namespace class": "namespace n {{ class K {{ public: {0} int seed; }}; }}",
}


def _dump(root: Path, side: str, header: str, backend: str) -> AbiSnapshot:
    work = root / side
    work.mkdir()
    (work / "api.h").write_text(f"#pragma once\n{header}\n")
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-g0", "-xc++", "-", "-Wl,-soname,libx.so"]
        + ["-o", work / "libx.so"],
        input='extern "C" int keep() { return 0; }',
        text=True,
        check=True,
    )
    return run_dump(
        work / "libx.so",
        "elf",
        [work / "api.h"],
        version=side,
        lang="c++",
        lang_explicit=True,
        frontend=backend,
        compile=CompileContext(
            gcc_path="clang++" if backend == "clang" else "g++", frontend=backend
        ),
        public_headers=[work / "api.h"],
    )


def _compiles(header: str, client: str) -> bool:
    run = subprocess.run(
        ["g++", "-fsyntax-only", "-xc++", "-"],
        input=f"{header}\nint main() {{ return {client}; }}\n",
        text=True,
        capture_output=True,
    )
    return run.returncode == 0


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("shape", [*_SHAPES, "free"])
@pytest.mark.parametrize("case", CASES)
def test_a_lost_template_is_reported_when_its_client_stops_compiling(
    tmp_path: Path, backend: str, shape: str, case: str
) -> None:
    for tool in ("g++", "clang++", backend):
        if not shutil.which(tool):
            pytest.skip(f"needs {tool}")
    *members, client = CASES[case]
    if shape == "free":
        if "const" in case or "static" in case:
            pytest.skip("a member qualifier")
        headers, client = members, client.replace("K().", "")
    else:
        headers = [_SHAPES[shape].format(member) for member in members]
        client = client if shape == "class" else f"n::{client}"
    assert _compiles(headers[0], client)
    result = compare(
        *(
            _dump(tmp_path, side, header, backend)
            for side, header in zip(("old", "new"), headers)
        )
    )
    lost = [c for c in result.changes if c.kind.value == "inline_function_removed"]
    assert bool(lost) is not _compiles(headers[1], client)
    assert len(lost) <= 1
    assert (result.verdict.value == "API_BREAK") is bool(lost)
