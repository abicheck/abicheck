# SPDX-License-Identifier: Apache-2.0
"""Audit TLS hold, finalization and reopen with two controlled worker exits."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_two_workers import PROFILES, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_two_workers import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_two_workers.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_two_workers_matches_lean() -> None:
    table = _table()
    assert table == [
        [p.name, p.representative.name, str(p.changed).lower(), *map(str, p.trace)]
        for p in PROFILES
    ]
    assert len(table) == 16
    assert len({rep for _, rep, *_ in table}) == len(REPRESENTATIVES) == 14


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tls_two_workers_frozen_clients(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-two-workers", compiler=compiler)
    (tmp_path / f"elf-two-workers-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert len(report["controls"]) == 2
    rows = report["rows"]
    assert len(rows) == 16
    for name, rep, broken, *obs in _table():
        assert report["representatives"][name] == rep
        assert rows[name] == rows[rep]
        assert rows[name]["trace"] == tuple(map(int, obs))
        assert rows[name]["compatible"] == (broken == "false")

    both = rows["mask-3-unloadable/first-first"]
    first_only = rows["mask-1-unloadable/first-first"]
    assert both["trace"] == (0, 1, 1, 1, 1, 1, 12, 1, 123, 0, 0)
    assert first_only["trace"] == (0, 1, 1, 1, 13, 0, 13, 0, 13, 0, 0)
    assert both["compatible"] and not first_only["compatible"]
    providers = report["providers"]
    for level in ("L0", "L2", "L4+L5"):
        assert (
            providers[both["provider"]][level]
            == providers[first_only["provider"]][level]
        )
    assert rows["mask-3-nodelete/second-first"]["trace"][-2:] == (1, 1)
