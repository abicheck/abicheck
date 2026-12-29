# SPDX-License-Identifier: Apache-2.0
"""Audit GCC's inherited immovable parameter against Clang lowering."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_deleted_moves import (
    Mode,
    case_name,
    inherited_argument,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_deleted_moves import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_deleted_moves.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_deleted_move_schedule_matches_lean() -> None:
    assert _table() == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            *(
                str(
                    inherited_argument(old, clang=c) != inherited_argument(new, clang=c)
                ).lower()
                for c in (False, True)
            ),
            *(str(x) for c in (False, True) for x in observations(old, new, clang=c)),
        ]
        for old, new in product(Mode, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++-14", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC 14, Clang and GNU readelf",
)
def test_cxx_frozen_deleted_moves_at_l2(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "deleted-moves"
    report = replay(output, audit=audit)
    if audit:
        (tmp_path / "deleted-moves-summary.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    rows = report["rows"]
    assert len(rows) == 16
    assert len(report["clang_signatures"]) == (4 if audit else 0)
    assert len(list(output.glob("compare-*"))) == (16 if audit else 11)
    assert sum(row["l2"] == "BREAKING" for row in rows.values()) == 8
    for name, canonical, gcc_break, clang_break, *values in _table():
        expected = tuple(map(int, values))
        row = rows[name]
        assert row["comparison_case"] == (name if audit else canonical)
        assert row["diagnostics"] == rows[canonical]["diagnostics"]
        assert row["reference"] == (expected[:6] if audit else None)
        assert row["clang_provider"] == (expected[6:] if audit else None)
        assert row["compact"] == expected[3:4]
        assert (row["compact"] != (1,)) == (gcc_break == "true")
        assert (row["l2"] == "BREAKING") == (clang_break == "true")
    lost = rows["nontrivial-move-only-to-immovable"]
    recovered = rows["immovable-to-nontrivial-move-only"]
    assert lost["l2"] == "API_BREAK"
    assert recovered["l2"] == "COMPATIBLE_WITH_RISK"
    assert (lost["l4_l5"], recovered["l4_l5"]) == ("API_BREAK", "COMPATIBLE_WITH_RISK")
    assert lost["compact"] == (3,)
    assert recovered["compact"] == (2,)
    if audit:
        assert rows["immovable-to-immovable"]["clang_provider"][3] == 2
        mixed = report["mixed_immovable"]
        # Driver and linker defaults can change ELF hardening between compilers.
        # The replay independently requires no calling-convention diagnostic.
        risks = {
            item["kind"]
            for item in mixed["diagnostics"]
            if item["compatibility_decision"] == "COMPATIBLE_WITH_RISK"
        }
        assert risks <= {"cet_protection_weakened"}, mixed
        expected = {"COMPATIBLE_WITH_RISK"} if risks else {"NO_CHANGE", "COMPATIBLE"}
        assert mixed["l2"] in expected, mixed
