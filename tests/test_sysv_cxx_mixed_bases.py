# SPDX-License-Identifier: Apache-2.0
"""Audit mixed empty-base address conflicts against the Lean schedule."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_mixed_bases import PROFILES, SHAPE, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_mixed_bases import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_mixed_bases.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_mixed_bases_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.shared and p.swapped).lower(),
            *map(str, (*SHAPE, *Profile(p.shared, False).offsets, *SHAPE, *p.offsets)),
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
def test_sysv_cxx_mixed_bases_native(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    report = replay(tmp_path / "mixed-bases", compiler=compiler, frontend=frontend)
    (tmp_path / f"layout-mixed-bases-{compiler}-{frontend}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert len(report["rows"]) == 4
    for name, broken, *offsets in _table():
        row = report["rows"][name]
        assert row["trace"] == tuple(map(int, offsets))
        assert row["compatible"] == (broken == "false")
        assert row["L0"]["diagnostics"] == []
    control = report["rows"]["distinct-swapped"]["L2"]
    assert control["verdict"] == "COMPATIBLE"
    [finding] = control["diagnostics"]
    assert finding["kind"] == "base_class_position_changed"
    assert finding["compatibility_decision"] == "COMPATIBLE"
