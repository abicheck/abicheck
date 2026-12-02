"""A direct lambda alias retains its call-operator pointer category in snapshots."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_static import ALIAS, CATEGORIES
from abiforge.run.lambda_static import build
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_static_lambda_pointer_category_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    if subprocess.run(
        [
            "clang++",
            "-std=c++23",
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        input="using T = decltype([]() static {});\n",
        text=True,
        capture_output=True,
        timeout=15,
    ).returncode:
        pytest.skip("requires a compiler with C++23 static lambdas")

    paths = {}
    for label, state in (("member", (False, True)), ("static", (True, False))):
        snapshot, _ = build(tmp_path / label, "clang++", "-std=c++23", backend, state)
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        assert load_snapshot(paths[label]).lambda_call_static == {
            ALIAS: state[0],
            "unchanged::Callback": False,
        }
        if label == "static":
            paths["older"] = tmp_path / "older.json"
            save_snapshot(
                replace(snapshot, lambda_call_static=None, lambda_call_kinds=None),
                paths["older"],
            )
            assert load_snapshot(paths["older"]).lambda_call_static is None

    report = tmp_path / "report.json"
    for before, after, expected in (
        ("member", "static", [CATEGORIES]),
        ("static", "member", [CATEGORIES[::-1]]),
        ("older", "static", []),
    ):
        result = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode in ({2, 4} if expected else {0}), result.stderr
        changes = json.loads(report.read_text())["changes"]
        pointer_changes = [
            (f["old_value"], f["new_value"])
            for f in changes
            if f["kind"] == "typedef_base_changed"
            and f.get("old_value") in CATEGORIES
            and f["symbol"] == "Callback"
            and ALIAS in f["description"]
        ]
        assert pointer_changes == expected
