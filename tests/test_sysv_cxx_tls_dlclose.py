# SPDX-License-Identifier: Apache-2.0
"""Match the TLS dlclose matrix against Lean and a frozen glibc client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_dlclose import PROFILES, RELEASED
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_dlclose import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_dlclose.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_dlclose_matches_lean() -> None:
    assert _table() == [
        [p.name, str(p != RELEASED).lower(), *map(str, p.trace)] for p in PROFILES
    ]
    assert len({tuple(row[2:]) for row in _table()}) == 4


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_tls_dlclose_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-dlclose", compiler=compiler)
    (tmp_path / f"elf-dlclose-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert len(rows) == 4
    for name, broken, *trace in _table():
        assert rows[name]["trace"] == tuple(map(int, trace))
        assert rows[name]["compatible"] == (broken == "false")
    for suffix in ("unloadable", "nodelete"):
        armed = rows[f"registered-{suffix}"]
        skipped = rows[f"skipped-{suffix}"]
        assert all(armed[level] == skipped[level] for level in ("L0", "L2", "L4+L5"))
        assert armed["trace"] != skipped["trace"]
    assert {name for name, row in rows.items() if row["L0"]["diagnostics"]} == {
        "registered-nodelete",
        "skipped-nodelete",
    }
