"""Real compiler and stored-snapshot evidence for aggregate designator order."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.run.aggregate_designators import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_aggregate_designator_order_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontends")

    compact = replay(tmp_path, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 48
    assert compact["executed_scenarios"] == 28
    assert compact["checker_release_pairs"] == 16

    paths = {}
    for label, state in (
        ("original", (False, False)),
        ("reordered", (False, True)),
        ("renamed", (True, False)),
    ):
        snapshot = build(tmp_path / label, "clang++", "-std=c++20", backend, state)
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        if label == "reordered":
            next(
                r for r in snapshot.declarations.types if r.name == "Packet"
            ).cxx_designator_order = None
            paths["legacy"] = tmp_path / "legacy.json"
            save_snapshot(snapshot, paths["legacy"])

    for target, expected in (
        (
            "reordered",
            [
                (
                    "aggregate_designator_order_changed",
                    "api::Packet",
                    "a, b, value",
                    "b, a, value",
                )
            ],
        ),
        ("renamed", [("field_renamed", "Packet", "a", "alpha")]),
        ("legacy", []),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", paths["original"], paths[target], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == (2 if expected else 0), result.stderr
        assert [
            (
                finding["kind"],
                finding["symbol"],
                finding["old_value"],
                finding["new_value"],
            )
            for finding in json.loads(report.read_text())["changes"]
        ] == expected
