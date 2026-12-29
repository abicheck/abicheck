# SPDX-License-Identifier: Apache-2.0
"""Check the Lean plan and the compiled contracts on both indirect paths."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_indirect_membership import (
    BRANCHES,
    CHANNEL_WIDTH,
    WITNESSES,
    cases,
    witness,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_indirect_membership import replay


def test_indirect_membership_schedule_matches_lean() -> None:
    path = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_indirect_membership.csv"
    )
    with path.open() as f:
        plan = list(csv.reader(f))
    expected = []
    for name, old, new in cases():
        widths = [
            str(layout.width(branch)) for branch in BRANCHES for layout in (old, new)
        ]
        expected.append(
            [name, witness(old, new) or "", *widths, *[str(CHANNEL_WIDTH)] * 2]
        )
    assert plan == expected
    assert Counter(row[1] for row in plan) == dict(
        zip(("", *WITNESSES), (4, 5, 5, 2), strict=True)
    )


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_l2_and_frozen_client_on_indirect_virtual_base_membership(
    tmp_path: Path,
) -> None:
    rows = replay(tmp_path / "indirect-membership")
    (tmp_path / "layout-indirect-membership.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    assert len(rows) == 16
    assert Counter(row["l2"] for row in rows.values()) == {
        "BREAKING": 12,
        "NO_CHANGE": 4,
    }
    assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
    assert all(row["frozen_channel_widths"] == (40, 40) for row in rows.values())
    assert rows["absent-to-left"]["frozen_branch_widths"] == (16, 24, 16, 16)
    assert rows["absent-to-right"]["frozen_branch_widths"] == (16, 16, 16, 24)
    assert rows["left-to-right"]["frozen_branch_widths"] == (24, 16, 16, 24)
    assert rows["left-to-shared"]["frozen_branch_widths"] == (24, 24, 16, 24)
