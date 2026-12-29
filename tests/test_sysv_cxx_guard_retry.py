# SPDX-License-Identifier: Apache-2.0
"""Check the static guard retry model against Lean and a frozen glibc client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_retry import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_retry import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_retry.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_retry_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.trace != Profile(False, p.throws).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[3:]) for row in _table()}) == len(REPRESENTATIVES) == 3


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "nm")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU nm",
)
def test_sysv_cxx_guard_retry_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "guard", compiler=compiler)
    assert report["release_traces"] == {
        "succeeds": (73, 73, 73, 1),
        "throws": (-1, 73, 73, 2),
    }
    rows = report["rows"]
    assert len(rows) == 4
    for name, representative, broken, *events in _table():
        row = rows[name]
        assert report["representatives"][name] == representative
        assert row["trace"] == rows[representative]["trace"] == tuple(map(int, events))
        assert row["compatible"] == (broken == "false")
    retry, seal = (report["providers"][name] for name in ("retry", "seal"))
    for level, verdict in (
        ("L0", "UNCONFIRMED"),
        ("L2", "NO_CHANGE"),
        ("L4+L5", "NO_CHANGE"),
    ):
        assert retry[level]["verdict"] == verdict
        assert retry[level] == seal[level]
    assert retry["L0"]["diagnostics"] == retry["L2"]["diagnostics"] == []

    (tmp_path / f"guard-retry-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
