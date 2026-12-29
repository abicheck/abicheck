# SPDX-License-Identifier: Apache-2.0
"""Check versioned lazy initializer resolution with old glibc clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_versioned_plt import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_lazy_plt import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_versioned_plt.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_versioned_plt_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.exports != "hidden").lower(),
            str(
                p.trace[:-3] != Profile("hidden", p.visible, p.mode).trace[:-3]
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(added, *trace) for _, added, _, *trace in _table()}) == 24


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_versioned_plt_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(
        tmp_path / "versioned-plt", client_compiler=compiler, versioned=True
    )
    assert report["scenario"] == "versioned"
    assert "guard_seed@SEED_1" in report["consumer"]["seed_relocation"]
    assert "File: libfallback.so" in report["consumer"]["version_needs"]
    assert "Name: SEED_1" in report["consumer"]["version_needs"]
    rows = report["rows"]
    assert len(rows) == 24
    for name, added, broken, *trace in _table():
        row = rows[name]
        assert (row["exports"] != "hidden") == (added == "true")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")

    providers = report["providers"]
    assert providers["wrong"]["elf"]["seed_exports"] == ["guard_seed@@SEED_2"]
    assert providers["matching"]["elf"]["seed_exports"] == ["guard_seed@@SEED_1"]
    assert providers["dual"]["elf"]["seed_exports"] == [
        "guard_seed@@SEED_2",
        "guard_seed@SEED_1",
    ]
    for level, verdict in (("L0", "UNCONFIRMED"), ("L2", "COMPATIBLE_WITH_RISK")):
        text = []
        for name in ("wrong", "matching", "dual"):
            evidence = providers[name][level]
            assert evidence["verdict"] == verdict
            text.append(
                {
                    (c["kind"], c["symbol"], c["description"])
                    for c in evidence["diagnostics"]
                }
            )
        assert text[0] == text[1] == text[2]
    wrong = rows["wrong-global-lazy-cold"]
    dual = rows["dual-global-lazy-cold"]
    assert wrong["trace"][-4:] == (17, 73, -1, 73)
    assert dual["trace"][-4:] == (41, 73, 41, 73)

    (tmp_path / f"guard-versioned-plt-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
