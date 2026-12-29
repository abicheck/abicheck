# SPDX-License-Identifier: Apache-2.0
"""Check independently preempted guard and storage with a frozen glibc client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_sharing import GUARD, STORAGE
from abiforge.model.sysv_cxx_guard_third_scope import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_third_scope import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_third_scope.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_third_scope_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.guard_export).lower(),
            str(p.storage_export).lower(),
            str(
                p.trace != Profile(False, False, p.third_global, p.right_call).trace
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert (
        len({(guard, storage, *trace) for _, guard, storage, _, *trace in _table()})
        == 16
    )
    assert len({tuple(trace) for _, _, _, _, *trace in _table()}) == 10


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_third_scope_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "third-scope", client_compiler=compiler)
    assert report["owner_values"] == {"left": 0, "right": 1, "third": 2}
    rows = report["rows"]
    assert len(rows) == 16
    for name, guard, storage, broken, *trace in _table():
        row = rows[name]
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
        expected = {
            name
            for name, present in ((GUARD, guard), (STORAGE, storage))
            if present == "true"
        }
        provider = report["providers"][row["exports"]]
        assert provider["elf"]["symbols"] == dict.fromkeys(expected, "GLOBAL")
        assert provider["L0"]["verdict"] == "UNCONFIRMED"
        assert provider["L2"]["verdict"] == (
            "COMPATIBLE_WITH_RISK" if expected else "NO_CHANGE"
        )
        for level, kind in (("L0", "var_added"), ("L2", "var_added_elf_only")):
            assert {
                c["symbol"] for c in provider[level]["diagnostics"] if c["kind"] == kind
            } == expected

    (tmp_path / f"guard-third-scope-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
