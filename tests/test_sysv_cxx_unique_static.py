# SPDX-License-Identifier: Apache-2.0
"""Check namespace-local GNU unique behavior against Lean and old clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_unique_static import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_unique_static import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_unique_static.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_unique_static_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.observed != Profile(True, True, p.separate).observed).lower(),
            str(not p.left_unique).lower(),
            str(not p.right_unique).lower(),
            *map(str, p.observed),
        ]
        for p in PROFILES
    ]


@pytest.mark.integration
@pytest.mark.parametrize("client_compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version() or not all(which(t) for t in ("g++", "readelf")),
    reason="requires glibc SysV AMD64, GCC and GNU readelf",
)
def test_sysv_cxx_unique_static_native(tmp_path: Path, client_compiler: str) -> None:
    if not which(client_compiler):
        pytest.skip(f"requires {client_compiler}")
    report = replay(tmp_path / "unique", client_compiler=client_compiler)
    rows = report["rows"]
    assert len(rows) == 8
    for name, broken, left_lost, right_lost, *trace in _table():
        row = rows[name]
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
        for side, lost in (("left", left_lost), ("right", right_lost)):
            assert bool(row["L0"][side]["diagnostics"]) == (lost == "true")
    same = rows["weak-unique-same"]
    separate = rows["weak-unique-separate"]
    assert same["L0"] == separate["L0"]
    assert not same["compatible"] and separate["compatible"]

    (tmp_path / f"unique-static-{client_compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
