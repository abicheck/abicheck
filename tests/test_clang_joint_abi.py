# SPDX-License-Identifier: Apache-2.0
"""Tie the joint schedule to Lean and replay the Clang observations."""

from __future__ import annotations

import csv
import os
import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.clang_joint_abi import TARGETS, layout, representative, schedule
from abiforge.run.clang_joint_abi import _signature, replay


def test_joint_schedule_matches_lean() -> None:
    fixture = Path(__file__).parents[1] / "formal/fixtures/clang_joint_abi.csv"
    counts = Counter("".join(map(str, representative(cell))) for cell in schedule(True))
    with fixture.open() as stream:
        rows = {
            (target, cell): int(count) for target, cell, count in csv.reader(stream)
        }
    assert rows == {
        (target, cell): n for target in TARGETS for cell, n in counts.items()
    }
    assert len(rows) == 24
    assert sum(rows.values()) == 192
    assert len({tuple(layout(cell)) for cell in schedule(False)}) == 8


def test_call_parser_keeps_aarch64_constant_aggregate_as_one_argument() -> None:
    signature = {"result": "[2 x i64]", "params": [["[2 x i64]"]]}
    assert (
        _signature(
            "%1 = tail call [2 x i64] @roundtrip([2 x i64] [i64 42, i64 64]) #5",
            caller=True,
        )
        == signature
    )
    assert (
        _signature(
            "define dso_local [2 x i64] @roundtrip([2 x i64] %0) local_unnamed_addr #0 {",
            caller=False,
        )
        == signature
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.timeout(1200)
def test_joint_clang_native_replay(tmp_path: Path) -> None:
    driver = which("clang-19")
    linker = which("ld.lld-19")
    qemu = which("qemu-aarch64")
    qemu_i386 = which("qemu-i386")
    emulated = dict(zip(TARGETS[1:], (qemu, qemu_i386), strict=True))
    if (
        not driver
        or not linker
        or (platform.system(), platform.machine()) != ("Linux", "x86_64")
    ):
        pytest.skip("requires Clang 19 and LLD 19 on Linux x86-64")
    compact = tmp_path / "compact"
    compact.mkdir()
    report = replay(compact, driver, linker, qemu, qemu_i386=qemu_i386)
    for target in TARGETS:
        rows = report["targets"][target]["rows"]
        assert len(rows) == 8
        for cell, row in rows.items():
            assert row["database"] == row["matched"]
            if cell == "000":
                assert row["matched"]["verdict"] == "NO_CHANGE"
                runtime = (
                    "passed"
                    if target == TARGETS[0] or emulated.get(target)
                    else "emulator-unavailable"
                )
                assert row["runtime"] == runtime
            else:
                assert row["matched"]["verdict"] == "BREAKING"
                assert row["runtime"] == "abi-mismatch"
                assert any(finding[-1] for finding in row["matched"]["findings"])
    rows = report["targets"][TARGETS[0]]["rows"]
    assert rows["100"]["transport"]["result"] == "void"
    assert rows["111"]["transport"]["result"] == "i40"

    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        full = tmp_path / "full"
        full.mkdir()
        reference = replay(full, driver, linker, qemu, qemu_i386=qemu_i386, full=True)
        for target in TARGETS:
            full_rows = reference["targets"][target]["rows"]
            assert len(full_rows) == 64
            assert {
                name: full_rows[name] for name in report["targets"][target]["rows"]
            } == report["targets"][target]["rows"]
