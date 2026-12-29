# SPDX-License-Identifier: Apache-2.0
"""Check weak guard preemption against ELF diagnostics, glibc and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_sharing import GUARD, STORAGE
from abiforge.model.sysv_cxx_guard_weak_scope import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_sharing import replay_weak_scope


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_weak_scope.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_weak_scope_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.weak).lower(),
            str(
                p.trace
                != Profile(False, p.first_global, p.right_load, p.right_call).trace
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(changed, *trace) for _, changed, _, *trace in _table()}) == 16
    assert len({tuple(trace) for _, _, _, *trace in _table()}) == 12


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_weak_scope_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay_weak_scope(tmp_path / "weak-scope", client_compiler=compiler)
    rows = report["rows"]
    assert len(rows) == 16
    for name, weak, broken, *trace in _table():
        row = rows[name]
        assert row["binding"] == ("weak" if weak == "true" else "unique")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")

    for side in ("left", "right"):
        unique = report["providers"]["unique"][side]
        weak = report["providers"]["weak"][side]
        assert unique["elf"]["symbols"] == {GUARD: "GNU_UNIQUE", STORAGE: "GNU_UNIQUE"}
        assert weak["elf"]["symbols"] == {GUARD: "WEAK", STORAGE: "WEAK"}
        assert unique["L0"]["diagnostics"] == unique["L2"]["filtered"] == []
        assert weak["L2"]["verdict"] == unique["L2"]["verdict"] == "NO_CHANGE"
        kept = weak["L0"]["diagnostics"]
        filtered = weak["L2"]["filtered"]
        assert {(c["kind"], c["symbol"]) for c in kept} == {
            ("symbol_binding_lost_unique", GUARD),
            ("symbol_binding_lost_unique", STORAGE),
        }
        assert {(c["symbol"], c["description"]) for c in kept} == {
            (c["symbol"], c["description"]) for c in filtered
        }

    (tmp_path / f"guard-weak-scope-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
