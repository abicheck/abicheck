# SPDX-License-Identifier: Apache-2.0
"""Check two-eightbyte classes with frozen callers and the Lean plan."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_nested_calls import (
    Layout,
    case_name,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_nested_calls import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_nested_calls.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_nested_call_schedule_matches_lean() -> None:
    assert _table() == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            str(old != new).lower(),
            *(str(value) for value in observations(old, new)),
        ]
        for old, new in product(Layout, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_nested_calls_at_l2(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "nested-calls"
    rows = replay(output, audit=audit)
    if audit:
        (tmp_path / "nested-calls-summary.json").write_text(
            json.dumps(rows, indent=2) + "\n", encoding="utf-8"
        )
    assert len(rows) == 9
    assert len(list(output.glob("compare-*"))) == (9 if audit else 7)
    for name, canonical, changed, *values in _table():
        expected = tuple(map(int, values))
        row = rows[name]
        assert row["reference"] == (expected if audit else None)
        assert row["compact"] == expected[:4]
        assert row["comparison_case"] == (name if audit else canonical)
        assert row["diagnostics"] == rows[canonical]["diagnostics"]
        assert row["l0"] == "UNCONFIRMED"
        assert row["l2"] == ("BREAKING" if changed == "true" else "NO_CHANGE")
