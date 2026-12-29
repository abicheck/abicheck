# SPDX-License-Identifier: Apache-2.0
"""Check unversioned fallback, startup warnings and hard version gating."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_unversioned_need import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_unversioned_need import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1]
        / "formal/fixtures/sysv_cxx_guard_unversioned_need.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_unversioned_need_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.shape not in ("plain", "plain-missing")).lower(),
            str(p.shape in ("retained", "empty-required")).lower(),
            str(p.trace != Profile("retained", p.lazy, p.rescue).trace).lower(),
            *map(str, (*p.trace, *p.startup_trace)),
        ]
        for p in PROFILES
    ]
    assert (
        len({representative for _, representative, *_ in _table()})
        == len(REPRESENTATIVES)
        == 17
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_unversioned_need_frozen_clients(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "unversioned-need", client_compiler=compiler)
    assert "guard_seed@SEED_1" in report["consumer"]["seed_relocation"]
    assert set(report["frozen_sha256"]) == {"frozen", "startup"}
    assert len(report["release_traces"]) == 6
    rows = report["rows"]
    assert len(rows) == 30
    for name, representative, _, _, broken, *obs in _table():
        row = rows[name]
        startup = report["startup"][row["provider"]]
        assert report["representatives"][name] == representative
        assert row["trace"] == rows[representative]["trace"] == tuple(map(int, obs[:5]))
        assert row["loader_diagnostic"] == rows[representative]["loader_diagnostic"]
        assert startup["trace"] == tuple(map(int, obs[5:]))
        assert row["compatible"] == (broken == "false")

    assert rows["plain-lazy-none"]["loader_diagnostic"] == ""
    assert (
        "no version information available"
        in report["startup"]["plain"]["loader_diagnostic"]
    )
    assert report["startup"]["plain"]["call_compatible"]
    assert report["startup"]["empty-required"]["loader_diagnostic"] == ""
    assert "SEED_1' not found" in report["startup"]["empty-other"]["loader_diagnostic"]
    assert report["providers"]["plain"]["L2"]["verdict"] == "BREAKING"
    assert report["providers"]["empty-required"]["L2"]["verdict"] == "NO_CHANGE"

    (tmp_path / f"guard-unversioned-need-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
