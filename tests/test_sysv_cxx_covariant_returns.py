# SPDX-License-Identifier: Apache-2.0
"""Check the qualified caller separately from the covariant vtable slot."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_covariant_returns import (
    case_name,
    cases,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_covariant_returns import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_covariant_returns.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_covariant_return_schedule_matches_lean() -> None:
    assert _table() == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            str(not observations(old, new)[0]).lower(),
            *(str(value) for value in observations(old, new)),
        ]
        for old, new in cases()
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf", "nm")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_frozen_covariant_return_paths_at_l2(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "covariant-returns"
    report = replay(output, audit=audit)
    if audit:
        (tmp_path / "covariant-returns-summary.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    rows = report["rows"]
    assert len(rows) == 36
    assert len(report["clang_thunks"]) == (18 if audit else 0)
    assert len(list(output.glob("compare-*"))) == (36 if audit else 5)
    assert Counter(row["l2"] for row in rows.values()) == {
        "BREAKING": 15,
        "COMPATIBLE_WITH_RISK": 3,
        "NO_CHANGE": 18,
    }
    for name, canonical, broken, *values in _table():
        expected = tuple(map(int, values))
        row = rows[name]
        assert row["compact"] == expected[:1]
        assert (row["compact"] == (0,)) == (broken == "true")
        assert row["reference"] == (expected if audit else None)
        assert row["comparison_case"] == (name if audit else canonical)
        assert row["diagnostics"] == rows[canonical]["diagnostics"]
        if audit:
            assert row["reference"][-4:] == (1, 1, 1, 1)
    if audit:
        assert (
            "_ZTchn16_h16_N7Factory6selectEb"
            in report["clang_thunks"]["secondary-receiver-secondary-result-payload"]
        )
        assert (
            "_ZTcv0_n24_v0_n24_N7Factory6selectEb"
            in report["clang_thunks"]["virtual-receiver-virtual-result-payload"]
        )
        assert (
            "_ZTv0_n24_N7Factory6selectEb"
            in report["clang_thunks"]["virtual-receiver-virtual-result-token"]
        )
