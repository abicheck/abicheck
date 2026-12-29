# SPDX-License-Identifier: Apache-2.0
"""Check both named version requirements in one frozen consumer dependency chain."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_transitive_need import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_transitive_need import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_transitive_need.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_transitive_need_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            p.fallback,
            p.aux,
            str(p.trace != Profile("retained", "retained", p.lazy).trace).lower(),
            *map(str, (*p.trace, *p.startup)),
        ]
        for p in PROFILES
    ]
    assert (
        len({representative for _, representative, *_ in _table()})
        == len(REPRESENTATIVES)
        == 18
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_transitive_need_frozen_clients(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "transitive-need", client_compiler=compiler)
    assert "guard_seed@SEED_1" in report["consumer"]["seed_relocation"]
    assert len(report["startup"]) == 12
    rows = report["rows"]
    assert len(rows) == 24
    for name, representative, fallback, aux, broken, *obs in _table():
        row = rows[name]
        assert report["representatives"][name] == representative
        assert row["trace"] == rows[representative]["trace"] == tuple(map(int, obs[:5]))
        assert row["loader_diagnostic"] == rows[representative]["loader_diagnostic"]
        assert row["compatible"] == (broken == "false")
        assert report["startup"][f"{fallback}/{aux}"]["trace"] == tuple(
            map(int, obs[5:])
        )

    fallback = report["fallbacks"]["needs-only"]
    assert fallback["elf"]["has_verneed"] and fallback["elf"]["has_versym"]
    assert not fallback["elf"]["has_verdef"]
    assert fallback["L2"]["verdict"] == "BREAKING"
    plain = report["auxiliaries"]["plain"]["elf"]
    assert plain["seed_export"] == "aux_seed"
    assert plain["has_versym"] and not plain["has_verdef"]
    assert rows["needs-only/retained/lazy"]["loader_diagnostic"] == ""
    assert report["startup"]["needs-only/retained"]["trace"] == (1, 0, 17, 1, 0)
    assert rows["needs-only/wrong-node/lazy"]["process_status"] == 5
    assert "AUX_1' not found" in rows["needs-only/wrong-node/lazy"]["loader_diagnostic"]
    assert rows["needs-only/hole/lazy"]["process_status"] == 127
    assert (
        "undefined symbol: aux_seed, version AUX_1"
        in rows["needs-only/hole/lazy"]["loader_diagnostic"]
    )

    (tmp_path / f"guard-transitive-need-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
