"""Compiler and saved-snapshot checks for GNU line-marker observations."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.line_markers import FILES, LINES
from abiforge.run.line_markers import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_conditional_line_marker_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64, Clang, binutils and the header frontend")

    compact = replay(tmp_path, "clang++", backend, "c++17", reduced=True)
    assert compact["reference_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert compact["strict_rejections"] == compact["spelling_controls"] == 4

    paths = {}
    for state, location in (
        ("old", (LINES[0], FILES[0], False)),
        ("new", (LINES[1], FILES[1], False)),
        ("standard", (LINES[0], FILES[0], True)),
    ):
        snapshot, _ = build(
            tmp_path / f"saved-{state}", "clang++", "-std=c++17", backend, location
        )
        paths[state] = tmp_path / f"{state}.json"
        save_snapshot(snapshot, paths[state])

    for state, expected in (
        (
            "new",
            {
                ("constant_changed", "api::number", str(LINES[0]), str(LINES[1])),
                (
                    "constant_changed",
                    "api::filename",
                    json.dumps(FILES[0]),
                    json.dumps(FILES[1]),
                ),
            },
        ),
        ("standard", set()),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", paths["old"], paths[state], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == (2 if expected else 0), result.stderr
        actual = {
            (
                finding["kind"],
                finding["symbol"],
                finding["old_value"],
                finding["new_value"],
            )
            for finding in json.loads(report.read_text())["changes"]
        }
        assert actual == expected
