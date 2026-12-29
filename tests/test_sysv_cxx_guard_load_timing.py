# SPDX-License-Identifier: Apache-2.0
"""Check timing of third-DSO preemption and preservation of eager relocations."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_load_timing import PROFILES, REPRESENTATIVES, Profile
from abiforge.model.sysv_cxx_guard_sharing import GUARD, STORAGE
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_third_scope import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_load_timing.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_load_timing_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.exposed).lower(),
            str(
                p.trace != Profile(False, p.third_global, p.timing, p.right_call).trace
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert (
        len({(exposed, *trace) for _, _, exposed, _, *trace in _table()})
        == len(REPRESENTATIVES)
        == 23
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_load_timing_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "load-timing", client_compiler=compiler, timing=True)
    assert report["scenario"] == "load-timing"
    assert report["trace_columns"][-1] == "preserved_prior_relocations"
    rows = report["rows"]
    assert len(rows) == 24
    for name, representative, exposed, broken, *trace in _table():
        row = rows[name]
        assert report["representatives"][name] == representative
        assert row["trace"] == rows[representative]["trace"]
        assert row["exports"] == ("exposed" if exposed == "true" else "hidden")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")

    assert (
        rows["exposed-global-early-left-first"]["baseline"]
        != rows["exposed-global-early-right-first"]["baseline"]
    )
    assert (
        rows["exposed-global-early-left-first"]["trace"]
        == rows["exposed-global-early-right-first"]["trace"]
    )
    exposed = report["providers"]["exposed"]
    assert exposed["L0"]["verdict"] == "UNCONFIRMED"
    assert exposed["L2"]["verdict"] == "COMPATIBLE_WITH_RISK"
    assert {
        c["symbol"]
        for c in exposed["L2"]["diagnostics"]
        if c["kind"] == "var_added_elf_only"
    } == {GUARD, STORAGE}
    assert (
        rows["exposed-global-late-left-first"]["trace"]
        == rows["hidden-global-late-left-first"]["trace"]
    )
    assert rows["exposed-global-between-left-first"]["trace"][-4:] == (0, 0, 2, 2)

    (tmp_path / f"guard-load-timing-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
