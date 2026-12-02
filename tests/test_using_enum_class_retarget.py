"""Real compiler and stored API comparison for class-scope enum retargets."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.using_enum import MEMBERS, retarget_header
from abiforge.run.single_factors import inspect
from abiforge.run.using_enum import build_release
from abiforge.run.using_enum_class_retarget import replay
from abiforge.run.using_enum_retarget import build
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_class_using_enum_retarget_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontends")

    compact = replay(tmp_path, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 128
    assert compact["executed_scenarios"] == 32
    assert compact["checker_release_pairs"] == 16

    paths = {}
    for state, access, target, spelling, mixed in (
        ("old", "protected", 0, 0, False),
        ("retarget", "protected", 1, 0, False),
        ("widen_and_retarget", "public", 1, 0, False),
        ("widen", "public", 0, 0, False),
        ("spelling", "protected", 0, 1, False),
        ("mixed", "protected", 0, 0, True),
    ):
        snap, _ = build(
            tmp_path / f"stored-{state}",
            "clang++",
            "-std=c++20",
            backend,
            target,
            spelling,
            access=access,
            mixed=mixed,
        )
        paths[state] = tmp_path / f"{state}.json"
        save_snapshot(snap, paths[state])
        if state == "retarget":
            snap.enum_using_bindings = None
            paths["legacy"] = tmp_path / "legacy.json"
            save_snapshot(snap, paths["legacy"])

    for state, declaration in (
        (
            "renamed",
            retarget_header(0, 0, access="protected").replace("first", "renamed"),
        ),
        ("private_first", retarget_header(0, 0, access="private")),
        ("private_second", retarget_header(1, 0, access="private")),
    ):
        header, library = build_release(
            tmp_path / state, "clang++", "-std=c++20", declaration, ""
        )
        snap = inspect(library, header, backend, ["-std=c++20"])
        paths[state] = tmp_path / f"{state}.json"
        save_snapshot(snap, paths[state])

    for before, after, old_access, new_access, names in (
        ("old", "retarget", "protected", "protected", set(MEMBERS)),
        ("old", "widen_and_retarget", "protected", "public", set(MEMBERS)),
        ("widen", "retarget", "public", "protected", set(MEMBERS)),
        ("old", "mixed", "protected", "protected", {"busy"}),
        ("old", "widen", "", "", set()),
        ("old", "spelling", "", "", set()),
        ("old", "legacy", "", "", set()),
        ("old", "renamed", "", "", set()),
        ("private_first", "private_second", "", "", set()),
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
        if after != "renamed":
            assert result.returncode == (2 if names else 0), result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert sorted(
            (ch["kind"], ch["symbol"], ch["old_value"], ch["new_value"])
            for ch in changes
            if ch["kind"] == "constant_changed"
            and ch["symbol"].startswith("api::Port::")
        ) == sorted(
            (
                "constant_changed",
                f"api::Port::{name}",
                f"{old_access} api::first::{name}",
                f"{new_access} api::second::{name}",
            )
            for name in names
        )
