# SPDX-License-Identifier: Apache-2.0
"""COMDAT folding of a static member and resolution of its strong import."""

from __future__ import annotations

import json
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
_TABLE = Path(__file__).resolve().parents[1] / "formal/fixtures/instantiation.tsv"
_DECL = "template<class T,int I> struct VPool { static int take(T x); };"
_NAME = "_ZN5VPoolIaLi1EE4takeEa"


def _build(folder: Path, cc: str, mask: int, version: int) -> Path:
    folder.mkdir()
    for i in range(2):
        source = (
            _DECL
            + """
template<class T,int I> int VPool<T,I>::take(T x) { return x + I; }
static auto keep __attribute__((used)) = &VPool<signed char,0>::take;
"""
        )
        if mask & (1 << i):
            source += "static auto emitted __attribute__((used)) = &VPool<signed char,1>::take;"
        if i == 0:
            source += f"static int revision __attribute__((used)) = {version + 1};"
        run(
            [cc, "-std=c++17", "-O0", "-fPIC", "-xc++", "-c", "-", "-o", f"{i}.o"],
            cwd=folder,
            text=True,
            input=source,
            check=True,
        )
    run(
        [cc, "-shared", "-s", "-Wl,-soname,libv.so", "0.o", "1.o", "-o", "libv.so"],
        cwd=folder,
        check=True,
    )
    table = run(
        ["nm", "-D", "--defined-only", "libv.so"],
        cwd=folder,
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert table.count(" W " + _NAME + "\n") == int(bool(mask))
    return folder / "libv.so"


def _compare(old: Path, new: Path):
    p = old.parent / "report.json"
    p.unlink(missing_ok=True)
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={p}"]
    )
    assert p.is_file(), (result.output, result.exception)
    report = json.loads(p.read_text())
    fields = [report["verdict"], str(result.exit_code)]
    for c in report["changes"]:
        fields.extend(
            c.get(k) or "-"
            for k in ("kind", "symbol", "description", "old_value", "new_value")
        )
    return fields


def _probe(cc: str, old: Path, new: Path, index: int, breaks: bool):
    # Build the probe from scratch. It is never passed to compare.
    exe = old.parent / "caller"
    src = (
        _DECL
        + f"int main() {{return VPool<signed char,{index}>::take(7) != {7 + index};}}"
    )
    run(
        [cc, "-std=c++17", "-xc++", "-", "-L", str(old.parent), "-lv", "-o", str(exe)],
        text=True,
        input=src,
        check=True,
    )
    for image in (old, new):
        result = run(
            [exe],
            env={"LD_LIBRARY_PATH": str(image.parent), "LD_BIND_NOW": "1"},
            capture_output=True,
            text=True,
        )
        if image == new and breaks:
            assert result.returncode != 0 and _NAME in result.stderr
        else:
            assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("cc", ["g++", "clang++"])
@pytest.mark.parametrize("reduced", [True, False])
def test_comdat_reports(tmp_path: Path, cc: str, reduced: bool):
    if not which(cc) or not which("nm"):
        pytest.skip("needs a C++ compiler and nm")
    start = monotonic()
    rows = {
        (int(a), int(b)): ((int(p), int(q)), broken == "true", report)
        for a, b, p, q, broken, *report in (
            line.split("\t") for line in _TABLE.read_text(encoding="utf-8").splitlines()
        )
    }
    assert set(rows) == set(product(range(4), repeat=2))
    for p, broken, report in rows.values():
        assert rows[p][1:] == (broken, report)
    cases = {v[0] for v in rows.values()} if reduced else set(rows)
    assert len(cases) == (3 if reduced else 16)
    images = {
        (side, m): _build(tmp_path / f"{side}-{m}", cc, m, side)
        for side in (0, 1)
        for m in sorted({k[side] for k in cases})
    }
    for x, y in sorted(cases):
        _, broken, expected = rows[x, y]
        old, new = images[0, x], images[1, y]
        assert old.read_bytes() != new.read_bytes()
        _probe(cc, old, new, int(bool(x)), broken)
        assert _compare(old, new) == expected, (x, y)
    print(cc, len(cases), monotonic() - start)
