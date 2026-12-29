# SPDX-License-Identifier: Apache-2.0
"""Check mixed GNU unique and weak guard bindings against ELF, glibc and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_mixed_scope import PROFILES, Profile
from abiforge.model.sysv_cxx_guard_sharing import GUARD, STORAGE
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_sharing import replay_weak_scope


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_mixed_scope.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_mixed_scope_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.left_weak).lower(),
            str(p.right_weak).lower(),
            str(
                p.trace
                != Profile(
                    False, False, p.first_global, p.right_load, p.right_call
                ).trace
            ).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(left, right, *trace) for _, left, right, _, *trace in _table()}) == 32
    assert len({tuple(trace) for _, _, _, _, *trace in _table()}) == 12


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_mixed_scope_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay_weak_scope(
        tmp_path / "mixed-scope", client_compiler=compiler, mixed=True
    )
    rows = report["rows"]
    assert report["trace_columns"][-3:] == [
        "same_guard",
        "first_guard_owner",
        "second_guard_owner",
    ]
    assert len(rows) == 32
    for name, left, right, broken, *trace in _table():
        row = rows[name]
        bindings = tuple("weak" if bit == "true" else "unique" for bit in (left, right))
        assert row["binding"] == "-".join(bindings)
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
        for side, binding in zip(("left", "right"), bindings, strict=True):
            levels = report["providers"][binding][side]
            assert levels["L0"]["verdict"] == "UNCONFIRMED"
            assert levels["L2"]["verdict"] == "NO_CHANGE"
            expected = {GUARD, STORAGE} if binding == "weak" else set()
            assert {
                change["symbol"] for change in levels["L0"]["diagnostics"]
            } == expected
            assert {change["symbol"] for change in levels["L2"]["filtered"]} == expected

    (tmp_path / f"guard-mixed-scope-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
