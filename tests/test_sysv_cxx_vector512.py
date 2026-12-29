# SPDX-License-Identifier: Apache-2.0
"""Check the 512-bit local-target matrix against Lean and Clang."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_vector512 import (
    REPRESENTATIVES,
    SYMBOLS,
    TRANSITIONS,
    case_name,
    placements,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_vector512 import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_vector512.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_vector512_matches_lean() -> None:
    table = _table()
    assert len(table) == len(TRANSITIONS) == 81
    assert len({row[1] for row in table}) == len(REPRESENTATIVES) == 36
    for row, (old, new) in zip(table, TRANSITIONS, strict=True):
        before, after = placements(*old), placements(*new)
        changed = before != after
        assert row == [
            case_name(old, new),
            case_name(*representative(old, new)),
            *before,
            *after,
            str(changed).lower(),
            "97",
            "73",
            "104",
            "109",
            "113",
            "99",
            "93",
            *(
                []
                if changed
                else [
                    "37",
                    "38",
                    "40",
                    "43",
                    "47",
                    "52",
                    "58",
                    "65",
                    "110",
                    "114",
                    "77",
                    "87",
                    "98",
                    "105",
                    "63",
                    "84",
                    "91",
                    "57",
                    "78",
                    "85",
                    "31",
                    "37",
                    "31",
                ]
            ),
        ]


@pytest.mark.integration
@pytest.mark.parametrize("compact", (False, True), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_vector512_l2_and_frozen_client(tmp_path: Path, compact: bool) -> None:
    report = replay(tmp_path / "vector512", compact=compact)
    table = _table()
    assert set(report["rows"]) == {row[int(compact)] for row in table}
    count = len(SYMBOLS)
    for name, rep, *rest in table:
        before, after = tuple(rest[:count]), tuple(rest[count : 2 * count])
        changed, *native = rest[2 * count :]
        row = report["rows"][rep if compact else name]
        assert report["representatives"][name] == rep
        assert row["before"] == before
        assert row["after"] == after
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )
        symbols = {f[1] for f in row["diagnostics"]}
        assert symbols == {
            s for s, a, b in zip(SYMBOLS, before, after, strict=True) if a != b
        }
        assert bool(symbols) == (changed == "true")

    if compact:
        (tmp_path / "sysv-cxx-vector512-summary.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
