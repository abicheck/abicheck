# SPDX-License-Identifier: Apache-2.0
"""A result written through a typedef that a base class declares.

``ns::Num`` is ``int`` and the base's ``Num`` is ``long``. Lookup from the
member finds the base's one first ([class.member.lookup]), except where the
base depends on a template parameter ([temp.dep]). Replacing ``Num`` with
``int`` or with ``long`` is then a new type (a symbol does not hold the result, so
an old client reads the wrong width) or only a new spelling; the compiler says
which.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

#: The declarations before the class, its bases, and what its body adds.
_SHAPES = {
    "no base": ("", "", ""),
    "base": ("struct B { typedef long Num; };", ": B", ""),
    "base of a base": (
        "struct A { typedef long Num; }; struct B : A { };",
        ": public B",
        "",
    ),
    "second base": ("struct A { }; struct B { typedef long Num; };", ": A, B", ""),
    "nearer base": (
        "struct A { typedef int Num; }; struct B : A { typedef long Num; };",
        ": B",
        "",
    ),
    "base in a namespace": (
        "namespace in { struct B { typedef long Num; }; }",
        ": in::B",
        "",
    ),
    "base through an alias": (
        "struct A { typedef long Num; }; typedef A B;",
        ": B",
        "",
    ),
    "template base": (
        "template <class T> struct B { typedef long Num; };",
        ": B<int>",
        "",
    ),
    "own typedef": ("struct B { typedef int Num; };", ": B", "typedef long Num;"),
    "other class": ("struct B { typedef long Num; };", "", ""),
}


def _release(root: Path, side: str, shape: str, template: bool, result: str) -> Path:
    before, bases, member = _SHAPES[shape]
    head = "template <class T> " if template else ""
    owner = "K<int>" if template else "K"
    extern = "extern template struct K<int>;" if template else ""
    folder = root / side
    folder.mkdir()
    (folder / "api.h").write_text(
        f"#pragma once\nnamespace ns {{\ntypedef int Num;\n{before}\n"
        f"{head}struct K {bases} {{ {member} {result} get(); }};\n{extern}\n"
        f"typedef {owner} Used;\n}}\n"
    )
    scope = "K<T>" if template else "K"
    define = f"{head}auto {scope}::get() -> {result} {{ return 0; }}"
    explicit = "template struct K<int>;" if template else ""
    subprocess.run(
        ["g++", "-w", "-shared", "-fPIC", f"-I{folder}", "-xc++", "-"]
        + ["-o", folder / "libx.so"],
        input=f'#include "api.h"\nnamespace ns {{ {define}\n{explicit} }}\n',
        text=True,
        check=True,
    )
    return folder


def _returns(folder: Path, result: str) -> bool:
    """The compiler's answer to whether ``get`` returns *result*."""
    run = subprocess.run(
        ["g++", "-w", "-fsyntax-only", f"-I{folder}", "-xc++", "-"],
        input='#include "api.h"\n#include <type_traits>\nstatic_assert('
        f'std::is_same<decltype(ns::Used().get()), {result}>::value, "");\n',
        text=True,
        capture_output=True,
    )
    return run.returncode == 0


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("template", [False, True], ids=["class", "template"])
@pytest.mark.parametrize("shape", _SHAPES)
def test_an_inherited_typedef_is_the_type_the_compiler_finds(
    tmp_path: Path, shape: str, template: bool, backend: str
) -> None:
    if not shutil.which(backend) or not shutil.which("clang++"):
        pytest.skip(f"needs {backend} and clang++")
    compiler = "clang++" if backend == "clang" else "g++"
    results = ("Num", "int", "long")
    folders = {r: _release(tmp_path, r, shape, template, r) for r in results}
    snapshots = {
        result: run_dump(
            folder / "libx.so",
            "elf",
            [folder / "api.h"],
            version=result,
            lang="c++",
            lang_explicit=True,
            frontend=backend,
            compile=CompileContext(gcc_path=compiler, frontend=backend),
            public_headers=[folder / "api.h"],
        )
        for result, folder in folders.items()
    }
    named = {result: _returns(folders["Num"], result) for result in ("int", "long")}
    assert sorted(named.values()) == [False, True]
    for result, same in named.items():
        for sides in (("Num", result), (result, "Num")):
            verdict = compare(*(snapshots[side] for side in sides)).verdict.value
            # Two typedefs share the name, so a new spelling can be reported.
            assert (verdict == "BREAKING") is not same, sides
