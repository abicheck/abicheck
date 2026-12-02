"""Compiler and saved-snapshot evidence for deleted three-way comparisons."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.three_way_comparison import SYMBOLS
from abiforge.run.three_way_comparison import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_defaulted_three_way_deletion_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    compact = replay(tmp_path, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 48
    assert compact["executed_scenarios"] == 7
    assert compact["checker_release_pairs"] == 4

    paths = {}
    for label, state in (
        ("callable", (True, False)),
        ("deleted", (False, False)),
        ("spelled", (True, True)),
    ):
        snap, _ = build(tmp_path / label, "clang++", "-std=c++20", backend, state)
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])

    kind = "func_deleted" if backend == "clang" else "inline_function_removed"
    for before, after, expected, exit_code in (
        (
            "callable",
            "deleted",
            {(kind, symbol) for symbol in SYMBOLS},
            4 if backend == "clang" else 2,
        ),
        ("deleted", "callable", set(), 0),
        ("callable", "spelled", set(), 0),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == exit_code, result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert {
            (finding["kind"], finding["symbol"])
            for finding in changes
            if finding["kind"] in {"func_deleted", "inline_function_removed"}
        } == expected
