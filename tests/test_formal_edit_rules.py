# SPDX-License-Identifier: Apache-2.0
"""The tables of the general edit rules (``formal/lean/EditRulesExport.lean``)
against answers Lean and abicheck have no part in: the layout ``ctypes`` and
the compiler give, the diagnostics of two compilers, and programs built with
one version of a library and run with the other. One test then holds abicheck
to the same rows."""

from __future__ import annotations

import csv
import ctypes
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _lane_compare as lanes

FIXTURES = Path(__file__).resolve().parents[1] / "formal" / "fixtures"
Row = dict[str, str]

C = {
    "char": ctypes.c_char,
    "short": ctypes.c_int16,
    "int": ctypes.c_int32,
    "long": ctypes.c_int64,
    "float": ctypes.c_float,
    "double": ctypes.c_double,
}


def table(name: str) -> list[Row]:
    with (FIXTURES / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def native(*tools: str) -> list[pytest.MarkDecorator]:
    """Marks for a test that builds and runs x86-64 ELF programs."""
    machine = os.uname().machine if hasattr(os, "uname") else ""
    usable = sys.platform == "linux" and machine == "x86_64"
    return [
        pytest.mark.integration,
        pytest.mark.skipif(
            not (usable and all(map(shutil.which, tools))),
            reason=f"needs x86-64 Linux and {', '.join(tools)}",
        ),
    ]


compilers = pytest.mark.parametrize(
    "cc", [pytest.param(cc, marks=native(cc)) for cc in ("gcc", "clang")]
)


def run(*argv: object, **options: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(a) for a in argv], capture_output=True, text=True, timeout=120, **options
    )


def build(*argv: object) -> None:
    done = run(*argv)
    assert done.returncode == 0, done.stderr


def _ctype(spelling: str):
    name, _, count = spelling.partition("[")
    return C[name] * int(count[:-1]) if count else C[name]


def _structure(fields: list[tuple[str, object]], anonymous: tuple[str, ...] = ()):
    return type(
        "S", (ctypes.Structure,), {"_anonymous_": anonymous, "_fields_": fields}
    )


def _shape(layout, name: str) -> tuple[int, int, int]:
    offset = getattr(layout, name).offset
    return offset, ctypes.sizeof(layout), ctypes.alignment(layout)


# -- Reserved fields put into use ---------------------------------------------


def _members(row: Row, side: str) -> list[tuple[str, str]]:
    """``(name, type)`` of one version. ``a`` and ``z`` are not reserved."""
    region = [row["reserved"]] if side == "old" else row["new"].split()
    letter = "r" if side == "old" else "n"
    before = [("a", row["before"])] if row["before"] else []
    return [
        *before,
        *((f"{letter}{i}", t) for i, t in enumerate(region)),
        ("z", row["next"]),
    ]


def test_reserved_space_has_the_layout_of_the_c_abi() -> None:
    rows = table("reserved_space")
    for row in rows:
        for side in ("old", "new"):
            fields = [(name, _ctype(t)) for name, t in _members(row, side)]
            expected = tuple(int(row[f"{side}_{k}"]) for k in ("next", "size", "align"))
            assert _shape(_structure(fields), "z") == expected, (side, row)
    # The premises of the theorem hold in some rows, and in no row where a
    # field that is not reserved moved or changed its register.
    covered = [row for row in rows if row["covered"] == "1"]
    assert covered
    for row in covered:
        assert row["old_next"] == row["new_next"] and row["old_size"] == row["new_size"]
        assert row["next_passed_same"] == "1"
        assert row["before_passed_same"] == "1" or not row["before"]


def _declaration(row: Row, side: str) -> str:
    return "".join(
        re.sub(r"(\w+)(.*)", rf"\1 {name}\2; ", spelling)
        for name, spelling in _members(row, side)
    )


@compilers
def test_an_old_caller_passes_the_struct_by_value(cc: str, tmp_path: Path) -> None:
    """The caller has the old struct and the library the new one. The library
    returns the fields that are not reserved, one function for each."""
    calls = [
        (f"f{i}{name}", name, row)
        for i, row in enumerate(table("reserved_space"))
        for name in ("a", "z")
        if name == "z" or row["before"]
    ]
    # A lost argument reads what is left in registers and on the stack. Each
    # call has its own value and is preceded by one that overwrites both.
    scrub = "void scrub(" + "long, " * 6 + "double, double, double, double)"
    library = [
        scrub + " { volatile char pad[256]; for (int i = 0; i < 256; i++) pad[i] = 9; }"
    ]
    client = [f"#include <stdio.h>\n#include <string.h>\n{scrub};"]
    body = []
    for value, (symbol, name, row) in enumerate(calls, 100):
        library.append(
            f"struct S{symbol} {{ {_declaration(row, 'new')}}};"
            f" double {symbol}(struct S{symbol} s) {{ return s.{name}; }}"
        )
        client.append(
            f"struct S{symbol} {{ {_declaration(row, 'old')}}};"
            f" double {symbol}(struct S{symbol});"
        )
        body.append(
            f"{{ static struct S{symbol} s; memset(&s, 0x55, sizeof s); s.{name} = {value};"
            " scrub(1, 1, 1, 1, 1, 1, 1.5, 1.5, 1.5, 1.5);"
            f' printf("%d\\n", {symbol}(s) == {value}); }}'
        )
    (tmp_path / "lib.c").write_text("\n".join(library), encoding="utf-8")
    (tmp_path / "client.c").write_text(
        "\n".join([*client, "int main(void) {", *body, "return 0; }"]), encoding="utf-8"
    )
    so, program = tmp_path / "libs.so", tmp_path / "client"
    build(cc, "-w", "-O1", "-shared", "-fPIC", tmp_path / "lib.c", "-o", so)
    build(cc, "-w", "-O1", tmp_path / "client.c", so, "-o", program)
    answers = run(program, env={"LD_LIBRARY_PATH": str(tmp_path)}).stdout.split()
    assert len(answers) == len(calls)
    column = {"a": "before_passed_same", "z": "next_passed_same"}
    lost_in_registers = 0
    for (_, name, row), arrived in zip(calls, answers, strict=True):
        if row[column[name]] == "1":
            assert arrived == "1", (name, row)
        elif max(int(row["old_size"]), int(row["new_size"])) <= 16:
            assert arrived == "0", (name, row)
            lost_in_registers += 1
        # A caller that copies a large struct to the stack goes through a
        # register, where a callee may still find the value by accident.
    assert lost_in_registers


@pytest.mark.parametrize("mark", ["covered", "class changed"])
@pytest.mark.integration
@native("gcc", "strip")[1]
def test_abicheck_agrees_on_reserved_space(mark: str, tmp_path: Path) -> None:
    """Rows where only the register tells an edit from a harmless one must
    break, and rows under the premises of the theorem must not."""
    same = ("next", "size", "align")
    rows = [
        row
        for row in table("reserved_space")
        if row["before"] and all(row[f"old_{k}"] == row[f"new_{k}"] for k in same)
    ]
    if mark == "covered":
        rows = [row for row in rows if row["covered"] == "1"][::12]
    else:
        rows = [
            row
            for row in rows
            if "0" in (row["before_passed_same"], row["next_passed_same"])
        ]
    assert len(rows) >= 5
    for i, row in enumerate(rows):
        old, new = (
            lanes.build_side(
                tmp_path / f"{i}{side}",
                f"struct S {{ {_declaration(row, side).replace(' r0', ' reserved')}}};"
                " double f(struct S s);",
                '#include "lib.h"\ndouble f(struct S s) { return s.a + s.z; }',
            )
            for side in ("old", "new")
        )
        result = lanes.compare_sides(old, new, "dwarf")
        assert (result.verdict == "BREAKING") is (mark != "covered"), (row, result)


# -- Fields wrapped in an unnamed struct --------------------------------------


def test_unnamed_records_have_the_layout_of_the_c_abi() -> None:
    rows = table("unnamed_records")
    for row in rows:
        before = [(f"p{i}", C[t]) for i, t in enumerate(row["before"].split())]
        middle = [("x", C[row["first"]]), ("y", C[row["second"]])]
        after = ("z", C[row["next"]])
        flat = _structure([*before, *middle, after])
        inner = _structure(middle)
        wrapped = _structure([*before, ("u", inner), after], ("u",))
        for column, layout in (("flat", flat), ("wrapped", wrapped)):
            offsets = [getattr(layout, name).offset for name in "xyz"]
            assert offsets == [int(o) for o in row[column].split()], (column, row)
        kept = row["flat"].split()[:2] == row["wrapped"].split()[:2]
        assert kept is (row["in_place"] == "1"), row
    assert {row["in_place"] for row in rows} == {"0", "1"}


# -- Alignment of an alias ----------------------------------------------------


@compilers
def test_alias_alignment_in_a_client_struct(cc: str, tmp_path: Path) -> None:
    rows = table("alias_alignment")
    lines = ["#include <stddef.h>\n#include <stdio.h>\nint main(void) {"]
    for row in rows:
        attr = (
            f"__attribute__((aligned({row['attribute']})))" if row["attribute"] else ""
        )
        lines.append(
            f"{{ typedef {row['target']} t {attr}; struct S {{ char c; t x; char z; }};"
            ' printf("%zu %zu %zu %zu\\n", offsetof(struct S, x), offsetof(struct S, z),'
            " sizeof(struct S), _Alignof(struct S)); }"
        )
    (tmp_path / "probe.c").write_text("\n".join([*lines, "}"]), encoding="utf-8")
    build(cc, tmp_path / "probe.c", "-o", tmp_path / "probe")
    measured = run(tmp_path / "probe").stdout.splitlines()
    assert measured == [
        " ".join(row[k] for k in ("offset", "next", "size", "align")) for row in rows
    ]


# -- Implicit pointer conversions ---------------------------------------------


@pytest.mark.parametrize(
    ("compiler", "language"),
    [
        pytest.param(tool, language, marks=native(tool))
        for tool, language in (
            ("gcc", "c"),
            ("clang", "c"),
            ("g++", "cpp"),
            ("clang++", "cpp"),
        )
    ],
)
def test_pointer_conversions(compiler: str, language: str, tmp_path: Path) -> None:
    rows = table("pointer_conversions")
    unit = tmp_path / f"unit.{language}"
    lines = [
        f"void f{i}({row['from']} p) {{ {row['to']} q = p; (void)q; }}"
        for i, row in enumerate(rows)
    ]
    # The declarations share the first line, so row *i* is on line *i* + 2.
    unit.write_text("\n".join(["struct H; struct G;", *lines]) + "\n", encoding="utf-8")
    standard = "-std=c17" if language == "c" else "-std=c++17"
    limit = "-ferror-limit=0" if "clang" in compiler else "-fmax-errors=0"
    done = run(compiler, standard, "-pedantic", limit, "-fsyntax-only", unit)
    refused = {
        int(line)
        for line in re.findall(r"unit\.\w+:(\d+):\d+: (?:warning|error):", done.stderr)
    }
    answers = ["0" if i + 2 in refused else "1" for i in range(len(rows))]
    assert answers == [row[language] for row in rows]


# -- Which definition an old program reaches ----------------------------------


def _library(directory: Path, versions: dict[str, str], default: str) -> None:
    """``f`` in each given version, as a function that returns the number."""
    directory.mkdir()
    code = [
        f"int f_{v}(void) {{ return {n}; }}"
        f' __asm__(".symver f_{v},f{"@@" if v == default else "@"}{v}");'
        for v, n in versions.items()
    ]
    (directory / "f.c").write_text("\n".join(code), encoding="utf-8")
    script = "".join(f"{v} {{ global: f; local: *; }};\n" for v in versions)
    (directory / "f.map").write_text(script, encoding="utf-8")
    build(
        "gcc", "-shared", "-fPIC", directory / "f.c", "-Wl,-soname,libf.so",
        f"-Wl,--version-script={directory / 'f.map'}", "-o", directory / "libf.so",
    )  # fmt: skip


@pytest.mark.integration
@native("gcc")[1]
def test_symbol_binding(tmp_path: Path) -> None:
    client = tmp_path / "client.c"
    client.write_text(
        "#include <stdio.h>\nint f(void); int main(void) { printf("
        '"%d", f()); return 0; }',
        encoding="utf-8",
    )

    def program(library: Path) -> Path:
        out = library / "client"
        build("gcc", client, library / "libf.so", "-o", out)
        return out

    def answer(built: Path, used: Path) -> str:
        env = {"LD_LIBRARY_PATH": str(used), "LD_BIND_NOW": "1"}
        done = run(built, env=env)
        assert done.returncode == 0 or "f" in done.stderr
        return done.stdout

    _library(tmp_path / "old", {"V1": "1"}, "V1")
    old_program = program(tmp_path / "old")
    rows = table("symbol_binding")
    for i, row in enumerate(rows):
        new = tmp_path / f"new{i}"
        present = {v: row[v.lower()] for v in ("V1", "V2") if row[v.lower()]}
        _library(new, present, row["default"])
        assert answer(old_program, new) == row["old_program"], row
        assert answer(program(new), new) == row["new_program"], row
    # Kept, replaced and missing all occur.
    assert {row["old_program"] for row in rows} == {"1", "2", ""}
