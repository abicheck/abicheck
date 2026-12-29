# SPDX-License-Identifier: Apache-2.0
"""Check repeated abort with two pending guard requests against ELF and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_multiple_waiters import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_contention import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1]
        / "formal/fixtures/sysv_cxx_guard_multiple_waiters.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_multiple_waiters_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.trace != Profile(False, p.failures).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[3:]) for row in _table()}) == len(REPRESENTATIVES) == 4


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_guard_multiple_waiters_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(
        tmp_path / "multiple-waiters", compiler=compiler, scenario="multiple-waiters"
    )
    assert report["release_traces"] == {
        "0-failures": (73, 73, 0, 73, 0, 73, 1, 0, 2),
        "1-failures": (-1, 73, 0, 73, 1, 73, 2, 1, 2),
        "2-failures": (-1, -1, 1, 73, 1, 73, 3, 2, 2),
    }
    rows = report["rows"]
    assert len(rows) == 6
    for name, representative, broken, *events in _table():
        assert report["representatives"][name] == representative
        assert rows[name] == rows[representative]
        assert rows[name]["trace"] == tuple(map(int, events))
        assert rows[name]["compatible"] == (broken == "false")
    retry, seal = (report["providers"][policy] for policy in ("retry", "seal"))
    for level, verdict in (
        ("L0", "UNCONFIRMED"),
        ("L2", "NO_CHANGE"),
        ("L4+L5", "NO_CHANGE"),
    ):
        assert retry[level]["verdict"] == verdict
        assert retry[level] == seal[level]
    assert retry["L0"]["diagnostics"] == retry["L2"]["diagnostics"] == []

    (tmp_path / f"guard-multiple-waiters-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
