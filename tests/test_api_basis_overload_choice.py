"""The overload choices of the Lean API basis are the compiler's.

``formal/lean/AbiLean/ApiBasis/Function.lean`` decides which overload a client
calls, and through that every ``rebuilt`` outcome of the method, class and name
families. Its first version ranked a conversion by one number, so it called
``f(1)`` well-formed beside ``f(int)`` and ``f(const int &)``, and ambiguous
beside ``f(int)`` and ``f(double)`` for a ``char``: 494 of 3135 single-argument
calls. The rows are printed by ``formal/lean/OverloadChoiceExport.lean``; here
the compiler makes the same calls.
"""

from __future__ import annotations

import csv
import shutil
import subprocess
from pathlib import Path

import pytest

_ROWS = Path(__file__).parents[1] / "formal/fixtures/overload_choice.csv"
_TYPES = ("bool", "char", "int", "long", "double", "int *", "const int *", "R")
_ARGUMENTS = [
    f"{maker}<{ty}>()" for ty in (*_TYPES, "const R") for maker in ("value", "object")
]
_MEMBER_CALLS = [
    f"{maker}<{cv}T>().f(value<{ty}>())"
    for cv in ("", "const ")
    for maker in ("object", "value")
    for ty in ("int", "long")
]
_PRELUDE = """
struct R { int v; };
template<class T> T value();
template<class T> T &object();
using One = char (&)[1];
using Two = char (&)[2];
"""


def _function(name: str, result: str, qualifier: str, parameter: str) -> str:
    static = qualifier == "static"
    head, tail = ("static ", "") if static else ("", f" {qualifier}")
    return f"{head}{result} {name}({parameter}){tail};"


def _candidates(kind: str, first: str, second: str) -> str:
    if kind == "member":
        return _function("f", "One", first, "int") + _function(
            "f", "Two", second, "long"
        )
    template = "template<class = void> " if kind == "template" else ""
    return f"static One f({first}); {template}static Two f({second});"


def _program(rows: list[dict[str, str]]) -> str:
    lines = [_PRELUDE]
    for at, row in enumerate(rows):
        lines.append(
            f"struct S{at} {{ {_candidates(row['kind'], row['first'], row['second'])} }};"
        )
    # One generic caller for each form of call; the class is its argument.
    calls = {
        "function": [f"T::f({argument})" for argument in _ARGUMENTS],
        "member": _MEMBER_CALLS,
    }
    for kind, expressions in calls.items():
        for at, call in enumerate(expressions):
            lines.append(
                f"template<class T> constexpr auto {kind}{at}(int)"
                f" -> decltype(sizeof({call}), int()) {{ return sizeof({call}); }}\n"
                f"template<class T> constexpr int {kind}{at}(long) {{ return 0; }}"
            )
    lines.append('extern "C" int printf(const char *, ...);\nint main() {')
    for at, row in enumerate(rows):
        kind = "member" if row["kind"] == "member" else "function"
        digits = ", ".join(f"{kind}{n}<S{at}>(0)" for n in range(len(row["choices"])))
        lines.append(f"{{ constexpr int all[] = {{{digits}}};")
        lines.append('for (int one : all) printf("%d", one); printf("\\n"); }')
    return "\n".join([*lines, "}"])


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_the_model_chooses_the_overload_that_the_compiler_chooses(
    compiler: str, tmp_path: Path
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"needs {compiler}")
    with _ROWS.open() as file:
        rows = list(csv.DictReader(file))
    source = tmp_path / "calls.cpp"
    source.write_text(_program(rows))
    built = subprocess.run(
        [compiler, "-std=c++17", "-O0", "-w", source, "-o", tmp_path / "calls"],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr[:2000]
    measured = subprocess.run(
        [tmp_path / "calls"], capture_output=True, text=True, check=True
    ).stdout.split()
    assert len(measured) == len(rows) > 700
    wrong = [
        (row["kind"], row["first"], row["second"], row["choices"], choices)
        for row, choices in zip(rows, measured, strict=True)
        if row["choices"] != choices
    ]
    assert not wrong
