# SPDX-License-Identifier: Apache-2.0
"""A private or protected overload added beside a public one.

Each case is one class with a client's call that compiles against the old
header. The compiler says whether it still does against the new one, and both
header backends must report the addition as a source break exactly then.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict, compute_verdict
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
    pytest.mark.skipif(not shutil.which("g++"), reason="needs g++"),
]


class Case(NamedTuple):
    public: str
    hidden: str
    #: The call, with ``o`` for the object and ``c`` for a const one.
    call: str
    access: str = "private"


_TYPES = """struct R { int v; };
typedef int Num; typedef double Real;
"""
_CASES = {
    "converted argument": Case("int f(int v);", "int f(double v);", "o.f(3.0)"),
    "protected": Case("int f(int v);", "int f(double v);", "o.f(3.0)", "protected"),
    "through aliases": Case("int f(Num v);", "int f(Real v);", "o.f(3.0)"),
    "one of two arguments": Case(
        "int f(int v, int w);", "int f(double v, int w);", "o.f(3.0, 1)"
    ),
    "both arguments": Case(
        "int f(int v, int w);", "int f(double v, long w);", "o.f(3.0, 1L)"
    ),
    "default argument": Case(
        "int f(int v, int w = 1);", "int f(double v);", "o.f(3.0)"
    ),
    "object that is not const": Case("int f() const;", "int f();", "o.f()"),
    "const object": Case("int f();", "int f() const;", "o.f()"),
    "more arguments": Case("int f(int v);", "int f(int v, int w);", "o.f(3)"),
    "pointer without const": Case("int f(const R *r);", "int f(R *r);", "o.f(&r)"),
    "pointer with const": Case("int f(R *r);", "int f(const R *r);", "o.f(&r)"),
    "temporary": Case("int f(const R &r);", "int f(R &&r);", "o.f(R())"),
    "const reference beside a reference": Case(
        "int f(R &r);", "int f(const R &r);", "o.f(r)"
    ),
    "const reference beside a value": Case(
        "int f(R r);", "int f(const R &r);", "o.f(r)"
    ),
    "unrelated type": Case("int f(int v);", "int f(R r);", "o.f(3)"),
    "a third overload keeps the call": Case(
        "int f(int v); int f(R &r);", "int f(const R &r);", "o.f(r) + o.f(1)"
    ),
    "constructor": Case("NAME(int v);", "NAME(double v);", "(NAME(3.0), 1)"),
}


def _header(new: bool) -> str:
    lines = [_TYPES]
    for at, case in enumerate(_CASES.values()):
        hidden = f"{case.access}: {case.hidden}" if new else ""
        text = f"class NAME {{ public: {case.public} int last; {hidden} }};"
        lines.append(text.replace("NAME", f"K{at}q"))
    return "\n".join(lines) + "\n"


def _compiles(root: Path, at: int, case: Case) -> bool:
    make = "extern NAME &o;" if "NAME" not in case.call else ""
    source = f'#include "api.h"\nR r; {make}\nint use() {{ return {case.call}; }}\n'
    return not subprocess.run(
        ["g++", "-fsyntax-only", f"-I{root}", "-xc++", "-"],
        input=source.replace("NAME", f"K{at}q"),
        text=True,
        capture_output=True,
    ).returncode


@pytest.fixture(scope="module")
def roots(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    found = {}
    for side in ("old", "new"):
        root = tmp_path_factory.mktemp(side)
        (root / "api.h").write_text(_header(side == "new"))
        definitions = ['#include "api.h"']
        for at, case in enumerate(_CASES.values()):
            for text in (case.public, case.hidden if side == "new" else ""):
                for one in filter(None, (part.strip() for part in text.split(";"))):
                    one = one.replace(" = 1", "").replace("int f", "int NAME::f")
                    body = "{ return 1; }"
                    if one.startswith("NAME("):
                        one, body = f"NAME::{one}", "{}"
                    definitions.append(f"{one} {body}".replace("NAME", f"K{at}q"))
        subprocess.run(
            ["g++", "-w", "-shared", "-fPIC", f"-I{root}", "-xc++", "-"]
            + ["-o", root / "libx.so"],
            input="\n".join(definitions) + "\n",
            text=True,
            check=True,
        )
        found[side] = root
    return found


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_hidden_overload_that_takes_a_call_is_a_source_break(
    roots: dict[str, Path], backend: str
) -> None:
    driver = "clang++" if backend == "clang" else "g++"
    if not shutil.which(backend) or not shutil.which(driver):
        pytest.skip(f"needs {backend} and {driver}")
    old, new = (
        run_dump(
            root / "libx.so",
            "elf",
            [root / "api.h"],
            version=side,
            lang="c++",
            lang_explicit=True,
            frontend=backend,
            compile=CompileContext(gcc_path=driver, frontend=backend),
            public_headers=[root / "api.h"],
        )
        for side, root in roots.items()
    )
    changes = compare(old, new).changes
    broken, reported = set(), set()
    for at, (name, case) in enumerate(_CASES.items()):
        assert _compiles(roots["old"], at, case), name
        if not _compiles(roots["new"], at, case):
            broken.add(name)
        own = [c for c in changes if f"K{at}q" in f"{c.symbol} {c.description}"]
        assert own, name
        verdict = compute_verdict(own)
        assert verdict is not Verdict.BREAKING, (name, own)
        if verdict is Verdict.API_BREAK:
            reported.add(name)
    assert 0 < len(broken) < len(_CASES)
    assert reported == broken
