# SPDX-License-Identifier: Apache-2.0
"""Reconcile the Lean transport table with frozen compiler-generated callers."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_member_transport import (
    LAYOUTS,
    case_name,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_member_transport import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_member_transport.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_member_transport_schedule_matches_lean() -> None:
    assert _table() == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            str(old.method_parameter != new.method_parameter).lower(),
            str(old.method_first != new.method_first).lower(),
            *(str(value) for value in observations(old, new)),
        ]
        for old, new in product(LAYOUTS, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_member_transport_at_l2(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "member-transport"
    rows = replay(output, audit=audit)
    if audit:
        (tmp_path / "member-transport-summary.json").write_text(
            json.dumps(rows, indent=2) + "\n", encoding="utf-8"
        )
    assert len(rows) == 16
    scheduled = set(output.glob("compare-*"))
    assert len(scheduled) == (16 if audit else 9)
    for name, canonical, parameter, storage, *values in _table():
        row = rows[name]
        expected = tuple(map(int, values))
        changed = parameter == "true" or storage == "true"
        assert row["reference"] == (expected if audit else None)
        assert row["comparison_case"] == (name if audit else canonical)
        assert row["diagnostics"] == rows[canonical]["diagnostics"]
        assert row["compact"] == expected[:2]
        assert row["l0"] == "UNCONFIRMED"
        assert row["l2"] == ("BREAKING" if changed else "NO_CHANGE")
