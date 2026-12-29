# SPDX-License-Identifier: Apache-2.0
"""Check that guard abort leaves the initialized PLT binding in place for a waiter."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_concurrent_plt import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_concurrent_plt import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_concurrent_plt.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_concurrent_plt_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.exports != "hidden").lower(),
            str(
                p.trace[:-3]
                != Profile("hidden", p.visible, p.mode, p.throws).trace[:-3]
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(added, *trace) for _, added, _, *trace in _table()}) == 32


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_concurrent_plt_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "concurrent-plt", client_compiler=compiler)
    assert "guard_seed@SEED_1" in report["consumer"]["seed_relocation"]
    rows = report["rows"]
    assert len(rows) == 32
    for name, added, broken, *trace in _table():
        row = rows[name]
        assert (row["exports"] != "hidden") == (added == "true")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")

    dual = dict(
        zip(
            report["trace_columns"],
            rows["dual-global-lazy-cold-throws"]["trace"],
            strict=True,
        )
    )
    assert dual["first_result"] == -1
    assert dual["reader_result"] == dual["first_seed"] == dual["retry_seed"] == 41
    assert dual["guard_aborts"] == dual["reader_acquired"] == 1
    assert dual["initializer_attempts"] == 2
    assert dual["plt_in_first_initializer"] == dual["plt_in_retry"] == 2
    assert dual["late_default"] == 73
    for name in ("wrong", "matching", "dual"):
        assert report["providers"][name]["L2"]["verdict"] == "COMPATIBLE_WITH_RISK"

    (tmp_path / f"guard-concurrent-plt-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
