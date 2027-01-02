# SPDX-License-Identifier: Apache-2.0
"""Itanium direct-base order at a shared object returned by a DSO."""

from __future__ import annotations

import csv
import json
import os
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run
from time import monotonic

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.run.c_abi_l2 import native_glibc_version

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not native_glibc_version(), reason="Linux AMD64 with glibc"),
]
_TABLE = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_base_order.csv"
_MEASURE = r"""
#include "api.h"
#include <stdint.h>
#include <stdio.h>
static void measure(Pair *p) {
    static_assert(sizeof(Pair) == 12 && alignof(Pair) == 4);
    printf("%zu %zu\n", (uintptr_t)static_cast<Left*>(p) - (uintptr_t)p,
                        (uintptr_t)static_cast<Right*>(p) - (uintptr_t)p);
}
"""
_READER = (
    _MEASURE
    + """
extern "C" int check() {
    Pair *p = item();
    measure(p);
    return !(p->left == 11 && p->right == 22 && p->spare == 33);
}
"""
)
_WRITER = (
    _MEASURE
    + """
extern "C" int check();
int main() {
    Pair *p = item();
    measure(p);
    p->left = 11;
    p->right = 22;
    p->spare = 33;
    return check();
}
"""
)


def _build(d: Path, cc: str, key: int, version: int) -> Path:
    d.mkdir()
    bases = [
        ("public " if key & bit else "") + name
        for bit, name in [(2, "Left"), (4, "Right")]
    ]
    if key & 1:
        bases.reverse()
    (d / "api.h").write_text(
        "struct Left { int left; }; struct Right { int right, spare; }; "
        f'struct Pair: {", ".join(bases)} {{}}; extern "C" Pair* item();\n',
        encoding="utf-8",
    )
    (d / "lib.cpp").write_text(
        '#include "api.h"\nstatic Pair p;\n'
        f"static int revision __attribute__((used))={version + 1};\n"
        "Pair* item() {return &p;}\n",
        encoding="utf-8",
    )
    flags = [cc, "-std=c++17", "-O0"]
    shared = [*flags, "-shared", "-fPIC"]
    run(
        [
            *shared,
            "-g",
            "-Wl,--build-id=none",
            "-Wl,-soname,libv.so",
            "lib.cpp",
            "-o",
            "libv.so",
        ],
        cwd=d,
        check=True,
    )
    run(["strip", "-o", "bare.so", "libv.so"], cwd=d, check=True)
    # These independent peers are regenerated solely to witness the ABI impact.
    run(
        [*shared, "-xc++", "-", "-L.", "-lv", "-o", "libreader.so"],
        cwd=d,
        input=_READER,
        text=True,
        check=True,
    )
    if not version:
        run(
            [*flags, "-xc++", "-", "-L.", "-lreader", "-lv", "-o", "writer"],
            cwd=d,
            input=_WRITER,
            text=True,
            check=True,
        )
    return d


def _compare(a: Path, b: Path, x: int, y: int) -> list[str]:
    out = a / "report.json"
    out.unlink(missing_ok=True)
    args = [
        "compare",
        str(a / ("libv.so" if x == 1 else "bare.so")),
        str(b / ("libv.so" if y == 1 else "bare.so")),
        "-o",
        f"json={out}",
    ]
    for side, path, level in (("old", a, x), ("new", b, y)):
        if level == 2:
            args.extend(["--header", f"{side}={path / 'api.h'}"])
    result = CliRunner().invoke(main, args)
    assert out.is_file(), (result.output, result.exception)
    report = json.loads(out.read_text(encoding="utf-8"))
    fields = [report["verdict"], str(result.exit_code)]
    for c in report["changes"]:
        fields.extend(
            c[k] if c.get(k) is not None else "-"
            for k in ("kind", "symbol", "description", "old_value", "new_value")
        )
    return fields


def _probe(a: Path, b: Path, offsets: list[str], broken: bool) -> None:
    result = run(
        [str(a / "writer")],
        env={**os.environ, "LD_LIBRARY_PATH": str(b)},
        text=True,
        capture_output=True,
    )
    assert result.returncode == int(broken), result.stderr
    assert result.stdout.split() == offsets


@pytest.mark.parametrize("cc", ["g++", "clang++"])
@pytest.mark.parametrize("reduced", [True, False], ids=["basis", "full"])
def test_base_order(tmp_path: Path, cc: str, reduced: bool) -> None:
    if not which(cc) or not which("strip"):
        pytest.skip(f"requires {cc} and strip")
    start = monotonic()
    with _TABLE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    table = {(int(i), int(j)): row for i, j, *row in rows}
    assert set(table) == set(product(range(8), repeat=2)) and len(rows) == 64
    basis = {(int(r[0]), int(r[1])) for r in table.values()}
    assert basis == {(0, 0), (1, 0), (0, 1)}
    for row in table.values():
        assert row[6:] == table[int(row[0]), int(row[1])][6:]
    pairs = sorted(basis if reduced else table)
    builds = {
        (v, i): _build(tmp_path / f"{v}-{i}", cc, i, v)
        for v in range(2)
        for i in sorted({p[v] for p in pairs})
    }
    for v in range(2):
        assert (builds[v, 0] / "bare.so").read_bytes() == (
            builds[v, 1] / "bare.so"
        ).read_bytes()
    for i, j in pairs:
        a, b = builds[0, i], builds[1, j]
        assert (a / "bare.so").read_bytes() != (b / "bare.so").read_bytes()
        row = table[i, j]
        _probe(a, a, row[2:4] * 2, False)
        _probe(a, b, row[2:6], row[6] == "true")
        assert _compare(a, b, 1, 1) == row[7:]
    print(cc, len(pairs), "L1 pairs", round(monotonic() - start, 3), "s")
    if reduced:
        for i, j in pairs:
            a, b = builds[0, i], builds[1, j]
            for x, y in ((0, 0), (0, 1), (1, 0)):
                result = _compare(a, b, x, y)
                assert result[:2] == ["UNCONFIRMED", "1"]
                assert result[2::5] == (["dwarf_info_missing"] if x == 1 else [])


@pytest.mark.parametrize("cc", ["g++", "clang++"])
def test_base_order_headers(tmp_path: Path, cc: str) -> None:
    """Replace either or both DWARF inputs with the matching public header."""
    if not all(which(t) for t in (cc, "strip", "castxml")):
        pytest.skip(f"requires {cc}, strip and castxml")
    with _TABLE.open(encoding="utf-8", newline="") as f:
        basis = {
            (int(i), int(j)): report
            for i, j, rep_i, rep_j, *report in csv.reader(f)
            if (i, j) == (rep_i, rep_j)
        }
    assert set(basis) == {(0, 0), (1, 0), (0, 1)}
    builds = {
        (v, i): _build(tmp_path / f"{v}-{i}", cc, i, v)
        for v, i in product(range(2), repeat=2)
    }
    for (i, j), row in basis.items():
        for x, y in ((1, 2), (2, 1), (2, 2)):
            result = _compare(builds[0, i], builds[1, j], x, y)
            changes = result[2:]
            if x == 1:
                assert changes[0] == "dwarf_info_missing"
                changes = changes[5:]
            assert changes == row[7:]
            if i != j:
                assert result[:2] == ["BREAKING", "4"]
