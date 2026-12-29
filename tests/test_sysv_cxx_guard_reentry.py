# SPDX-License-Identifier: Apache-2.0
"""Check defined reentry into an independent local static with a frozen client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_reentry import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_reentry import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_reentry.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_reentry_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.trace != Profile(False, p.peer, p.start_one).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[3:]) for row in _table()}) == len(REPRESENTATIVES) == 6


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_guard_reentry_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "reentry", compiler=compiler)
    assert report["release_traces"] == {
        "per-slot-same-0": (0, 0, 100, -1, 100, 71, 1, 0, 1, 0),
        "per-slot-same-1": (1, 0, 101, -1, 101, 70, 1, 0, 1, 0),
        "per-slot-peer-0": (0, 1, 100, 71, 100, 71, 1, 1, 1, 1),
        "per-slot-peer-1": (1, 1, 101, 70, 101, 70, 1, 1, 1, 1),
    }
    rows = report["rows"]
    assert len(rows) == 8
    for name, representative, broken, *events in _table():
        assert report["representatives"][name] == representative
        assert rows[name] == rows[representative]
        assert rows[name]["trace"] == tuple(map(int, events))
        assert rows[name]["compatible"] == (broken == "false")
    per_slot, shared = (
        report["providers"][policy] for policy in ("per-slot", "global")
    )
    for level, verdict in (
        ("L0", "UNCONFIRMED"),
        ("L2", "NO_CHANGE"),
        ("L4+L5", "NO_CHANGE"),
    ):
        assert per_slot[level]["verdict"] == verdict
        assert per_slot[level] == shared[level]
    assert per_slot["L0"]["diagnostics"] == per_slot["L2"]["diagnostics"] == []

    (tmp_path / f"guard-reentry-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
