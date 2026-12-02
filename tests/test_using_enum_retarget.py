"""Typed client and CLI replay for retargeted enumerator imports."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.run.using_enum_retarget import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_using_enum_retarget_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontends")

    full = replay(tmp_path, "clang++", backend, "c++20")
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, "c++20", reduced=True)
    assert (full["executed_scenarios"], compact["executed_scenarios"]) == (32, 8)
    assert full["compact_rows"] == compact["compact_rows"]

    snapshots = {}
    for state, owner, spelling in (
        ("first", 0, 0),
        ("second", 1, 0),
        ("qualified", 0, 1),
        ("mixed", 0, 0),
    ):
        snap, _ = build(
            tmp_path / f"saved-{state}",
            "clang++",
            "-std=c++20",
            backend,
            owner,
            spelling,
            mixed=state == "mixed",
        )
        snapshots[state] = tmp_path / f"{state}.json"
        save_snapshot(snap, snapshots[state])
        if state == "second":
            snap.enum_using_bindings = None
            snapshots["legacy"] = tmp_path / "legacy.json"
            save_snapshot(snap, snapshots["legacy"])

    for state, names in (
        ("second", {"ready", "busy"}),
        ("mixed", {"busy"}),
        ("qualified", set()),
        ("legacy", set()),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", snapshots["first"], snapshots[state], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == (2 if names else 0), result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert {
            (change["kind"], change["symbol"], change["old_value"], change["new_value"])
            for change in changes
        } == {
            (
                "constant_changed",
                f"api::{name}",
                f"api::first::{name}",
                f"api::second::{name}",
            )
            for name in names
        }
