# SPDX-License-Identifier: Apache-2.0
"""Check L2 and old virtual callers across root slot transpositions."""

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_virtual_diamond import edits, native, representative
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_virtual_diamond import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_virtual_diamond.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))


def test_virtual_diamond_matches_lean() -> None:
    table = _table()
    assert len(table) == 14
    assert len({row[1] for row in table}) == 7
    assert table == [
        [
            e.name,
            representative(e).name,
            str(e.broken).lower(),
            *(str(n) for n in native(e, audit=False)),
            *(str(n) for n in native(e, audit=True)),
        ]
        for e in edits()
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang++", "readelf", "nm")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_virtual_diamond_frozen_client(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "diamond"
    report = replay(output, audit=audit)
    if audit:
        (tmp_path / "layout-diamond-dispatch.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    assert len(report["rows"]) == 14
    assert len(list(output.glob("compare-*"))) == (14 if audit else 7)
    assert len(report["clang_tables"]) == (8 if audit else 0)
    for name, rep, broken, *values in _table():
        row = report["rows"][name]
        assert row["comparison_case"] == (name if audit else rep)
        assert row["native"] == tuple(map(int, values[4:] if audit else values[:4]))
        assert row["l0"] == "UNCONFIRMED"
        assert row["l2"] == ("BREAKING" if broken == "true" else "NO_CHANGE")
        assert row["diagnostics"] == report["rows"][rep]["diagnostics"]
