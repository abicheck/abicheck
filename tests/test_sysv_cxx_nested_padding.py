# SPDX-License-Identifier: Apache-2.0
"""Verify nested tail padding projections against both compiler layouts and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_nested_padding import PROFILES, RELEASED
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_nested_padding import (
    MIXED_CHAINS,
    compare_deep_chain,
    replay,
    replay_chains,
    replay_mixed_chains,
)


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_nested_padding.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_nested_padding_matches_lean() -> None:
    assert _table() == [
        [p.name, str(p != RELEASED).lower(), *map(str, p.geometry)] for p in PROFILES
    ]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_sysv_cxx_nested_padding_chains(tmp_path: Path, compiler: str) -> None:
    if not native_glibc_version() or not which(compiler):
        pytest.skip(f"requires glibc SysV AMD64 and {compiler}")
    assert replay_chains(tmp_path / "chains", compiler) == {
        "chains": 245,
        "placement_checks": 758,
        "relative_basis": 15,
    }


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_sysv_cxx_mixed_alignment_native(tmp_path: Path, compiler: str) -> None:
    if not native_glibc_version() or not which(compiler):
        pytest.skip(f"requires glibc SysV AMD64 and {compiler}")
    assert replay_mixed_chains(tmp_path / "mixed-chains", compiler) == {
        "chains": 4240,
        "placement_checks": 4322,
    }


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize("mixed", [False, True], ids=["uniform", "mixed"])
def test_sysv_cxx_deep_padding_two_builds(
    tmp_path: Path, compiler: str, mixed: bool
) -> None:
    if not native_glibc_version() or not all(which(t) for t in (compiler, "strip")):
        pytest.skip(f"requires glibc SysV AMD64, {compiler} and strip")
    fixture = (
        MIXED_CHAINS
        if mixed
        else (
            Path(__file__).parents[1]
            / "formal/fixtures/sysv_cxx_nested_padding_chains.csv"
        )
    )
    with fixture.open(encoding="utf-8", newline="") as stream:
        fixture_rows = list(csv.reader(stream))[-2:]
    before, after = [
        [int(cell.split(":")[0]) for cell in row[-1].split("+")] for row in fixture_rows
    ]
    expected = [
        (f"Deep{i}", str(old * 8), str(new * 8))
        for i, (old, new) in enumerate(zip(before, after, strict=True), 1)
        if old != new
    ]
    report = compare_deep_chain(tmp_path / "deep", compiler, mixed=mixed)
    assert report["L0"] == {
        "change": "NO_CHANGE",
        "control": "NO_CHANGE",
        "offsets": [],
    }
    assert report["old.DWARF"]["offsets"] == report["new.DWARF"]["offsets"] == []
    assert report["L1"] == {
        "change": "BREAKING",
        "control": "NO_CHANGE",
        "offsets": expected,
    }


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
def test_sysv_cxx_nested_padding_native(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    report = replay(tmp_path / "nested-padding", compiler=compiler, frontend=frontend)
    (tmp_path / f"layout-nested-padding-{compiler}-{frontend}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert len(rows) == 4
    signatures = set()
    field_subjects = {}
    for name, broken, *geometry in _table():
        row = rows[name]
        assert row["trace"] == (*RELEASED.geometry, *map(int, geometry))
        assert row["compatible"] == (broken == "false")
        assert row["L0"]["diagnostics"] == []
        fields = tuple(
            sorted(
                (f["symbol"], f["old_value"], f["new_value"])
                for f in row["L2"]["diagnostics"]
                if f["kind"] == "type_field_offset_changed"
            )
        )
        signatures.add(fields)
        field_subjects[name] = tuple(subject for subject, _, _ in fields)
    assert len(signatures) == 4
    assert (
        field_subjects["prefix-separate-member-overlap"]
        == field_subjects["prefix-separate-member-ordinary"]
    )
