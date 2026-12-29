# SPDX-License-Identifier: Apache-2.0
"""Tie virtual base membership edits to the Lean plan and the native witnesses."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_virtual_membership import (
    ORDERS,
    cases,
    first_retained_value,
    width,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_virtual_membership import replay


def test_virtual_membership_generation_matches_lean() -> None:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_virtual_membership.csv"
    schedule = (*cases(), *((f"control-{i}", i, i) for i in range(len(ORDERS))))
    with path.open() as f:
        observed = list(csv.reader(f))
    assert observed == [
        [
            name,
            str(width(ORDERS[old])),
            str(width(ORDERS[new])),
            str(first_retained_value(ORDERS[old], ORDERS[new])),
        ]
        for name, old, new in schedule
    ]


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_l2_and_frozen_client_on_virtual_base_membership(tmp_path: Path) -> None:
    rows = replay(tmp_path / "memberships")
    (tmp_path / "layout-virtual-membership.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    changed = {name for name, row in rows.items() if row["l2"] == "BREAKING"}
    assert changed == {name for name, _, _ in cases()}
    assert len(rows) == 10
    assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
    assert rows["virtual-base-insertion-2"]["retained_a"] == 10
    assert rows["virtual-base-insertion-2"]["frozen_widths"] == (16, 24)
    assert rows["virtual-base-removal-2"]["retained_a"] == 10
    assert rows["virtual-base-removal-2"]["frozen_widths"] == (24, 16)
