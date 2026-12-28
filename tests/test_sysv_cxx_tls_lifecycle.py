# SPDX-License-Identifier: Apache-2.0
"""Match the C++ TLS lifecycle schedule against Lean and frozen clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_lifecycle import PROFILES, RELEASED
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_lifecycle import replay


def _table() -> dict[str, tuple[int, ...]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_lifecycle.csv"
    with fixture.open() as stream:
        return {name: tuple(map(int, values)) for name, *values in csv.reader(stream)}


def test_sysv_cxx_tls_lifecycle_matches_lean() -> None:
    expected = [(profile.name, profile.observations) for profile in PROFILES]
    assert list(_table().items()) == expected
    assert len(PROFILES) == len(set(_table().values())) == 4


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tls_lifecycle_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-lifecycle", compiler=compiler)
    (tmp_path / f"elf-lifecycle-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert {name: row["observations"] for name, row in rows.items()} == _table()
    assert {name for name, row in rows.items() if row["compatible"]} == {RELEASED.name}
    assert {row["L0"]["verdict"] for row in rows.values()} == {"UNCONFIRMED"}
    assert {row["L2"]["verdict"] for row in rows.values()} == {"NO_CHANGE"}
    assert {row["L4+L5"]["verdict"] for row in rows.values()} == {"NO_CHANGE"}
    assert {row["trace"][-1] for row in rows.values()} == {2}
    assert {tuple(row["elf"]["imports"]) for row in rows.values()} == {
        tuple(report["released"]["imports"])
    }
