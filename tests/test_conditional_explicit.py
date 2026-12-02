"""Compiler and saved-snapshot checks for conditional explicit specifiers."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.run.conditional_explicit import SYMBOLS, build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_conditional_explicit_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontends")

    compact = replay(tmp_path, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 64
    assert compact["executed_scenarios"] == 14
    assert compact["checker_release_pairs"] == 4

    paths = {}
    for label, state in (
        ("implicit", (False, False)),
        ("explicit", (True, False)),
        ("spelled", (False, True)),
    ):
        snapshot, _ = build(
            tmp_path / f"saved-{label}", "clang++", "-std=c++20", backend, state
        )
        explicit_value = {
            fn.mangled: fn.is_explicit for fn in snapshot.declarations.functions
        }
        assert all(explicit_value[symbol] is state[0] for symbol in SYMBOLS[backend])
        assert explicit_value["_ZNK3api7ControlcviEv"] is False
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])

    for old, new, suffix, exit_code in (
        ("implicit", "explicit", "added", 2),
        ("explicit", "implicit", "removed", 0),
        ("implicit", "spelled", "", 0),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command("compare", paths[old], paths[new], "-o", f"json={report}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == exit_code, result.stderr
        actual = {
            (
                finding["kind"],
                finding["symbol"],
                finding["old_value"],
                finding["new_value"],
            )
            for finding in json.loads(report.read_text())["changes"]
        }
        expected = (
            {
                (f"ctor_explicit_{suffix}", symbol, old, new)
                for symbol in SYMBOLS[backend]
            }
            if suffix
            else set()
        )
        assert actual == expected
