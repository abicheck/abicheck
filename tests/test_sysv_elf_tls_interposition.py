# SPDX-License-Identifier: Apache-2.0
"""Verify two dependency orders against the Lean TLS binding schedule."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_elf_tls_interposition import PROFILES, REPRESENTATIVES, SIDES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_elf_tls_interposition import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_elf_tls_interposition.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_elf_tls_interposition_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            p.representative.name,
            *(str(value) for side in SIDES for value in p.expected(side)),
        ]
        for p in PROFILES
    ]
    assert len({tuple(row[2:]) for row in _table()}) == len(REPRESENTATIVES) == 4


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang++", "ld.bfd", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_elf_tls_interposition_frozen_clients(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "tls-interposition", compiler=compiler)
    (tmp_path / f"elf-interposition-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert len(rows) == 9
    for name, canonical, *values in _table():
        row = rows[name]
        assert report["representatives"][name] == canonical
        actual = tuple(x for side in SIDES for x in row["native"][side])
        assert actual == tuple(map(int, values))
        assert row["L0"] == rows[canonical]["L0"]
        for side, other in (("left", "right"), ("right", "left")):
            diagnostics = row["L0"][side]["diagnostics"]
            assert bool(diagnostics) == (row["native"][other][0] == 0)
            if diagnostics:
                assert diagnostics[0]["kind"] == "symbolic_binding_mode_changed"
