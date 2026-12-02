"""Compiler and saved-snapshot evidence for namespace-scope enum imports."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.run.using_enum import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_using_enum_removals_survive_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    full = replay(tmp_path, "clang++", backend, "c++20")
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, "c++20", reduced=True)
    assert full["executed_scenarios"] == 18
    assert compact["executed_scenarios"] == 14
    assert compact["compact_rows"] == full["compact_rows"]

    snapshots = {}
    for state in ("all", "one", "none", "explicit", "directive"):
        path = tmp_path / f"{state}.json"
        snap, _ = build(
            tmp_path / f"saved-{state}", "clang++", "-std=c++20", backend, state
        )
        save_snapshot(snap, path)
        snapshots[state] = path
        if state == "none":
            snap.enum_using_bindings = None
            snapshots["legacy"] = tmp_path / "legacy.json"
            save_snapshot(snap, snapshots["legacy"])

    for state, gone in (
        ("one", {"api::busy"}),
        ("none", {"api::ready", "api::busy"}),
        ("explicit", set()),
        ("directive", set()),
        ("legacy", set()),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", snapshots["all"], snapshots[state], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == (2 if gone else 0), result.stderr
        changes = json.loads(report.read_text())["changes"]
        removed = {
            change["symbol"]: change["old_value"]
            for change in changes
            if change["kind"] == "constant_removed"
        }
        assert removed == {
            name: name.replace("api::", "api::status::") for name in gone
        }
