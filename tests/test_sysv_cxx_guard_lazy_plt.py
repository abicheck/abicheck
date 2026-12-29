# SPDX-License-Identifier: Apache-2.0
"""Check the lazy PLT binding of a guarded initializer against glibc and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_lazy_plt import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_lazy_plt import GUARD, STORAGE, replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_lazy_plt.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_lazy_plt_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.exposed).lower(),
            str(p.trace != Profile(False, p.visible, p.mode).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(exposed, *trace) for _, exposed, _, *trace in _table()}) == 12


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_lazy_plt_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "lazy-plt", client_compiler=compiler)
    assert report["consumer"]["data_symbols"] == {GUARD: "WEAK", STORAGE: "WEAK"}
    assert "R_X86_64_JUMP_SLOT" in report["consumer"]["seed_relocation"]
    rows = report["rows"]
    assert len(rows) == 12
    for name, exposed, broken, *trace in _table():
        row = rows[name]
        assert row["exports"] == ("exposed" if exposed == "true" else "hidden")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
    exposed = report["providers"]["exposed"]
    assert exposed["L0"]["verdict"] == "UNCONFIRMED"
    assert exposed["L2"]["verdict"] == "COMPATIBLE_WITH_RISK"
    assert ("func_added_elf_only", "guard_seed") in {
        (c["kind"], c["symbol"]) for c in exposed["L2"]["diagnostics"]
    }
    assert rows["exposed-global-lazy-cold"]["trace"][1:5] == (0, 0, 0, 2)
    assert rows["exposed-global-lazy-warm"]["trace"][1:5] == (0, 1, 1, 1)

    (tmp_path / f"guard-lazy-plt-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
