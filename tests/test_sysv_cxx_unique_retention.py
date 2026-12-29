# SPDX-License-Identifier: Apache-2.0
"""Compare GNU-unique lookup and unload with the bounded Lean model."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_unique_retention import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_unique_retention import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_unique_retention.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_unique_retention_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.trace != Profile(True, p.lookup).trace).lower(),
            str(not p.unique).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]


@pytest.mark.integration
@pytest.mark.parametrize("client_compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version() or not all(which(t) for t in ("g++", "readelf")),
    reason="requires glibc SysV AMD64, GCC and GNU readelf",
)
def test_sysv_cxx_unique_retention_native(tmp_path: Path, client_compiler: str) -> None:
    if not which(client_compiler):
        pytest.skip(f"requires {client_compiler}")
    report = replay(tmp_path / "retention", client_compiler=client_compiler)
    rows = report["rows"]
    assert len(rows) == 4
    for name, broken, lost_binding, *trace in _table():
        row = rows[name]
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
        assert bool(row["L0"]["diagnostics"]) == (lost_binding == "true")
    assert rows["weak-load-only"]["L0"] == rows["weak-lookup"]["L0"]
    assert (
        rows["weak-load-only"]["compatible"] and not rows["weak-lookup"]["compatible"]
    )

    (tmp_path / f"unique-retention-{client_compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
