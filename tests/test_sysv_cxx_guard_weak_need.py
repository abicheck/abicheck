# SPDX-License-Identifier: Apache-2.0
"""Check weak version-node requirements separately from weak imports."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_weak_need import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_weak_need import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_weak_need.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_weak_need_matches_lean() -> None:
    table = _table()
    assert table == [
        [
            p.name,
            p.representative.name,
            str(
                p.trace
                != Profile("retained", p.weak_need, p.weak_import, p.rescue).trace
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len(table) == 24
    assert (
        len({representative for _, representative, *_ in table})
        == len(REPRESENTATIVES)
        == 22
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_weak_need_frozen_clients(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "weak-need", client_compiler=compiler)
    assert len(report["release_traces"]) == 8
    rows = report["rows"]
    assert len(rows) == 24
    for name, representative, broken, *obs in _table():
        row = rows[name]
        assert report["representatives"][name] == representative
        assert row["trace"] == rows[representative]["trace"] == tuple(map(int, obs))
        assert row["loader_diagnostic"] == rows[representative]["loader_diagnostic"]
        assert row["compatible"] == (broken == "false")

    for consumer, audit in report["consumers"].items():
        assert "guard_seed@SEED_1" in audit["seed_relocation"]
        assert audit["seed_binding"] == (
            "WEAK" if "weak-import" in consumer else "GLOBAL"
        )
        assert audit["strong_seed_need"] == consumer.startswith("hard-need")
        if consumer.startswith("weak-need"):
            assert audit["version_flag_edit"]["old_flags"] == 0
            assert audit["version_flag_edit"]["new_flags"] == 2

    assert (
        "SEED_1' not found"
        in rows["removed/hard-need-weak-import/rescue"]["loader_diagnostic"]
    )
    assert (
        "undefined symbol: guard_seed, version SEED_1"
        in rows["removed/weak-need-strong-import/none"]["loader_diagnostic"]
    )
    weak_fallback = rows["removed/weak-need-weak-import/none"]
    assert weak_fallback["trace"] == (1, 0, 91, -1)
    assert not weak_fallback["compatible"]
    assert rows["removed/weak-need-weak-import/rescue"]["compatible"]
    for level in ("L0", "L2"):
        assert "symbol_version_node_removed" in {
            d["kind"] for d in report["providers"]["removed"][level]["diagnostics"]
        }

    (tmp_path / f"guard-weak-need-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
