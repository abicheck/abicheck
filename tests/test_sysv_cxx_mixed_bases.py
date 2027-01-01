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
    or not all(which(t) for t in ("g++", "clang", "readelf", "strip")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_mixed_bases_native(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    report = replay(tmp_path / "mixed-bases", compiler=compiler, frontend=frontend)
    _verify_reports(tmp_path / "mixed-bases", compiler, frontend, report)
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


def _expected_layout_reports():
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_mixed_base_reports.tsv"
    expected = {}
    for row in path.read_text(encoding="utf-8").splitlines():
        name, level, verdict, *finding = row.split("\t")
        known, changes = expected.setdefault((name, level), (verdict, []))
        assert known == verdict
        if finding:
            changes.append(finding)
    assert set(expected) == {
        (p.name, level) for p in PROFILES for level in ("L1", "L2")
    }
    return expected


def _verify_reports(root: Path, compiler: str, frontend: str, report: dict) -> None:
    """Compare Lean's eight diagnostic rows with the binary and header routes."""
    from subprocess import run

    from abiforge.checkers.abicheck import CHECKER, snapshot

    def operands(directory):
        run(
            [
                compiler,
                "-std=c++17",
                "-g",
                "-shared",
                "-fPIC",
                "-O2",
                "pilot.cpp",
                "-o",
                "debug.so",
            ],
            cwd=directory,
            check=True,
            timeout=30,
        )
        run(
            ["strip", "--strip-all", "-o", "stripped.so", "debug.so"],
            cwd=directory,
            check=True,
            timeout=30,
        )
        return [
            snapshot(
                directory / library,
                (),
                version=directory.name,
                is_cxx=True,
                compiler=compiler,
                backend=frontend,
                gcc_options=None,
                public_dump=True,
            )
            for library in ("stripped.so", "debug.so")
        ]

    expected = _expected_layout_reports()
    baseline = {}
    for p in PROFILES:
        if p.family not in baseline:
            baseline[p.family] = operands(root / f"{p.family}-release")
        old = baseline[p.family]
        new = operands(root / p.name)
        for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)):
            result = CHECKER.judge(old[i], new[j])
            findings = [
                [
                    f.kind.lower(),
                    f.symbol,
                    f.field_name or "",
                    f.old_value,
                    f.new_value,
                    f.text,
                ]
                for f in result.findings
                if f.symbol == "Layout"
            ]
            if i and j:
                verdict, rows = expected[p.name, "L1"]
                assert result.verdict == verdict
                assert sorted(findings) == sorted(rows)
            else:
                assert not findings and result.verdict != "BREAKING"
        verdict, rows = expected[p.name, "L2"]
        observed = report["rows"][p.name]["L2"]
        assert observed["verdict"] == verdict
        assert sorted(
            [
                [
                    f["kind"],
                    f["symbol"],
                    f.get("field_name") or "",
                    f["old_value"],
                    f["new_value"],
                    f["description"],
                ]
                for f in observed["diagnostics"]
                if f["symbol"] == "Layout"
            ]
        ) == sorted(rows)
