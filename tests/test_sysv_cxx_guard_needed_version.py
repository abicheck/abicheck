# SPDX-License-Identifier: Apache-2.0
"""Check named-version rejection, lazy symbol failure and late rescue."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_needed_version import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_needed_version import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_needed_version.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_needed_version_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.shape != "retained").lower(),
            str(p.shape == "removed").lower(),
            str(p.trace != Profile("retained", p.lazy, p.rescue).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert (
        len({(moved, removed, *trace) for _, _, moved, removed, _, *trace in _table()})
        == len(REPRESENTATIVES)
        == 9
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_needed_version_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "needed-version", client_compiler=compiler)
    assert "guard_seed@SEED_1" in report["consumer"]["seed_relocation"]
    assert len(report["release_traces"]) == 6
    rows = report["rows"]
    assert len(rows) == 18
    for name, representative, moved, removed, broken, *observations in _table():
        row = rows[name]
        assert report["representatives"][name] == representative
        assert (
            row["trace"]
            == rows[representative]["trace"]
            == tuple(map(int, observations))
        )
        assert row["loader_diagnostic"] == rows[representative]["loader_diagnostic"]
        assert row["compatible"] == (broken == "false")
        provider = report["providers"][row["provider"]]
        for level in ("L0", "L2"):
            findings = {change["kind"] for change in provider[level]["diagnostics"]}
            assert ("symbol_moved_version_node" in findings) == (moved == "true")
            assert ("symbol_version_node_removed" in findings) == (removed == "true")
    assert rows["hole-lazy-none"]["process_status"] == 127
    assert (
        "undefined symbol: guard_seed, version SEED_1"
        in rows["hole-lazy-none"]["loader_diagnostic"]
    )
    assert rows["hole-lazy-after"]["trace"] == (1, 0, 41, 2, 0)
    assert rows["removed-lazy-before"]["process_status"] == 5
    assert "SEED_1' not found" in rows["removed-lazy-before"]["loader_diagnostic"]

    (tmp_path / f"guard-needed-version-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
