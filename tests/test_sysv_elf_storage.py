# SPDX-License-Identifier: Apache-2.0
"""Replay the Linux SysV storage matrix and check Lean's schedule."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_elf_storage import PROFILES, RELEASED
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_elf_storage import replay


def _table() -> dict[str, tuple[int, ...]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_elf_storage.csv"
    with fixture.open() as stream:
        return {name: tuple(map(int, values)) for name, *values in csv.reader(stream)}


def test_sysv_elf_storage_matches_lean() -> None:
    assert list(_table().items()) == [
        (profile.name, profile.observations) for profile in PROFILES
    ]
    assert len(PROFILES) == len(set(_table().values())) == 8
    assert len({frozenset(profile.findings(headers=True)) for profile in PROFILES}) == 8


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_elf_storage_frozen_clients(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "storage", compiler=compiler)
    (tmp_path / f"elf-storage-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert {name: row["old_client"][:3] for name, row in rows.items()} == _table()
    assert {row["elf"]["tls_segment_alignment"] for row in rows.values()} == {64}
    assert rows[RELEASED.name]["L2"]["verdict"] == "NO_CHANGE"
    assert sum(row["L0"]["verdict"] == "BREAKING" for row in rows.values()) == 6
    assert sum(row["L2"]["verdict"] == "BREAKING" for row in rows.values()) == 7
    placement = report["placement_control"]
    assert placement["L0"] == rows["tls-64-16"]["L0"]
    assert placement["L2"]["verdict"] == "NO_CHANGE"
    assert placement["old_client_before"][2] == 0
    assert placement["old_client_after"][2] == 16
