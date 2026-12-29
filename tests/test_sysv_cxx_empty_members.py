# SPDX-License-Identifier: Apache-2.0
"""Compare a fixed C++ empty-member swap with Lean and a frozen client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_empty_members import GEOMETRY, PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_empty_members import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_empty_members.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def _diagnostic_class(p: Profile) -> int:
    if p.broken:
        return 2
    return int(p.swapped)


def test_sysv_cxx_empty_members_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.broken).lower(),
            str(p.swapped).lower(),
            str(_diagnostic_class(p)),
            *(
                str(value)
                for pair in zip(Profile(p.repeated, False).offsets, p.offsets)
                for value in pair
            ),
        ]
        for p in PROFILES
    ]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"),
    (
        ("g++", "clang"),
        ("clang++", "clang"),
        pytest.param(
            "g++",
            "castxml",
            marks=pytest.mark.skipif(not which("castxml"), reason="requires CastXML"),
        ),
    ),
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_empty_members_native(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    rows = replay(tmp_path / "members", compiler=compiler, frontend=frontend)["rows"]
    (tmp_path / f"layout-empty-members-{compiler}-{frontend}.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    assert len(rows) == 4
    for name, binary, source, classification, *addresses in _table():
        row = rows[name]
        assert row["compatible"] == (binary == "false")
        assert row["designated_initializer"]["accepted"] == (source == "false")
        assert (
            row["L2"]["verdict"]
            == ("NO_CHANGE", "API_BREAK", "BREAKING")[int(classification)]
        )
        assert row["trace"] == (*GEOMETRY, *GEOMETRY, *map(int, addresses[:2]))
        assert row["full"] == (*GEOMETRY, *GEOMETRY, *map(int, addresses))
