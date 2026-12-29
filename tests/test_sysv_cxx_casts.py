# SPDX-License-Identifier: Apache-2.0
"""Audit both projections for the same frozen cross-cast contract."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_casts import (
    EXPORTED,
    HIDDEN,
    MODES,
    TARGETS,
    cases,
    lost_targets,
    observes,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_casts import replay


def test_cxx_dynamic_cast_schedule_matches_lean() -> None:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_casts.csv"
    with path.open() as f:
        plan = list(csv.reader(f))
    expected = []
    for old, new in cases():
        observations = [
            str(observes(mask, i)) for i in range(len(TARGETS)) for mask in (old, new)
        ]
        expected.append(
            [
                f"{old}-to-{new}",
                str(bool(lost_targets(old, new))).lower(),
                *observations,
                "1",
                "1",
            ]
        )
    assert plan == expected
    assert Counter(row[1] for row in plan) == {"false": 9, "true": 7}


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_l2_and_frozen_client_on_cross_casts(tmp_path: Path, mode: str) -> None:
    rows = replay(tmp_path / mode, mode)
    (tmp_path / f"cast-{mode}-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    assert len(rows) == 16
    assert Counter(bool(row["lost_targets"]) for row in rows.values()) == {
        True: 7,
        False: 9,
    }
    assert rows["3-to-0"]["replacement_casts"] == (0, 0)
    assert rows["1-to-2"]["lost_targets"] == ("Left",)
    assert rows["0-to-3"]["replacement_casts"] == (11, 22)
    assert rows["0-to-3"]["lost_targets"] == ()
    assert all(row["complete_object_cast"] == 1 for row in rows.values())
    if mode == EXPORTED:
        assert Counter(row["l0"] for row in rows.values()) == {
            "BREAKING": 7,
            "UNCONFIRMED": 9,
        }
        assert Counter(row["l2"] for row in rows.values()) == {
            "BREAKING": 7,
            "NO_CHANGE": 9,
        }
    elif mode == HIDDEN:
        assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
        assert all(row["l2"] == "NO_CHANGE" for row in rows.values())
        assert Counter(row["l4_l5"] for row in rows.values()) == {
            "COMPATIBLE_WITH_RISK": 12,
            "NO_CHANGE": 4,
        }
        assert rows["0-to-1"]["source_findings"] == rows["3-to-1"]["source_findings"]
        assert rows["0-to-1"]["lost_targets"] == ()
        assert rows["3-to-1"]["lost_targets"] == ("Right",)
    else:
        assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
        assert Counter(row["l2"] for row in rows.values()) == {
            "API_BREAK": 7,
            "NO_CHANGE": 9,
        }
