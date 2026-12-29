# SPDX-License-Identifier: Apache-2.0
"""Check local-static contention with Lean and a frozen glibc client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_contention import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_contention import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_contention.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_contention_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.trace != Profile(False, p.overlap).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[3:]) for row in _table()}) == len(REPRESENTATIVES) == 3


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_guard_contention_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "contention", compiler=compiler)
    assert report["release_traces"] == {
        "serial": (73, 73, 73, 1, -1, 0),
        "overlap": (73, 73, 73, 1, 0, 0),
    }
    rows = report["rows"]
    assert len(rows) == 4
    for name, representative, broken, *events in _table():
        assert report["representatives"][name] == representative
        assert rows[name] == rows[representative]
        assert rows[name]["trace"] == tuple(map(int, events))
        assert rows[name]["compatible"] == (broken == "false")
    wait = report["providers"]["wait"]
    bypass = report["providers"]["bypass"]
    for level, verdict in (
        ("L0", "UNCONFIRMED"),
        ("L2", "NO_CHANGE"),
        ("L4+L5", "NO_CHANGE"),
    ):
        assert wait[level]["verdict"] == verdict
        assert wait[level] == bypass[level]
    assert wait["L0"]["diagnostics"] == wait["L2"]["diagnostics"] == []

    (tmp_path / f"guard-contention-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
