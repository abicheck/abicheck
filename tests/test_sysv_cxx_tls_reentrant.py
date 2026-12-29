# SPDX-License-Identifier: Apache-2.0
"""Compare reentrant TLS teardown with Lean and a frozen glibc client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_reentrant import PROFILES, RELEASED, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_reentrant import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_reentrant.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_reentrant_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            str(p.events != RELEASED.events).lower(),
            *map(str, p.events),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[3:]) for row in _table()}) == len(REPRESENTATIVES) == 3


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_tls_reentrant_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "reentrant", compiler=compiler)
    (tmp_path / f"elf-reentrant-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert len(rows) == 4
    for name, rep, broken, *events in _table():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row["events"] == tuple(map(int, events))
        assert (
            row["trace"]
            == (int(events[0] == "5"), len(events), int("".join(events)), 0) * 2
        )
        assert row["compatible"] == (broken == "false")
        assert row["trace"] == rows[rep]["trace"]
        for level in ("L0", "L2", "L4+L5"):
            assert row[level] == rows[rep][level]
            findings = row[level]["diagnostics"]
            if level == "L4+L5" and broken == "true":
                assert [item["kind"] for item in findings] == [
                    "source_parameter_effect_changed"
                ]
            else:
                assert findings == []
