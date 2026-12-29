# SPDX-License-Identifier: Apache-2.0
"""Check the Lean TLS hook schedule against frozen glibc clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_hook import HOOK, PROFILES, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_hook import replay


def _table() -> dict[str, tuple[str, int, int]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_hook.csv"
    with fixture.open() as stream:
        return {
            name: (rep, int(required), int(weak))
            for name, rep, required, weak in csv.reader(stream)
        }


def test_sysv_cxx_tls_hook_matches_lean() -> None:
    expected = {
        p.name: (
            p.representative.name,
            0 if p.exports_hook else 127,
            p.weak_first_access,
        )
        for p in PROFILES
    }
    assert _table() == expected
    assert len({(required, weak) for _, required, weak in expected.values()}) == 3
    assert {p.name for p in REPRESENTATIVES} == {rep for rep, _, _ in expected.values()}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "nm")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU nm",
)
def test_sysv_cxx_tls_hook_frozen_clients(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-hook", compiler=compiler)
    (tmp_path / f"elf-hook-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert set(rows) == set(_table())
    for name, (rep, required, weak) in _table().items():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row["required"]["exit"] == required
        assert row["weak"] == (weak, 83)
        assert row["L0"]["verdict"] == ("BREAKING" if required else "UNCONFIRMED")
        if required:
            assert f"undefined symbol: {HOOK}" in row["required"]["diagnostic"]
        for level in ("L0", "L2", "L4+L5"):
            assert row[level] == rows[rep][level]
    static = ("L0", "L2", "L4+L5")
    assert all(
        rows["dynamic-no-hook"][level] == rows["constant-no-hook"][level]
        for level in static
    )
    assert rows["dynamic-no-hook"]["weak"] != rows["constant-no-hook"]["weak"]
