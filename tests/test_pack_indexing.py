"""Compiler and saved-compare regression for concrete C++26 pack-index aliases."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import SHAPES
from abiforge.run.pack_indexing import PROBE_SYMBOLS, _compile_release, replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_concrete_pack_index_alias_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("clang++ cannot select C++26")
    flag = f"-std={standard}"
    macros = run(["clang++", flag, "-dM", "-E", "-x", "c++", "-"], tmp_path, "").stdout
    if "#define __cpp_pack_indexing " not in macros:
        pytest.skip("clang++ lacks C++26 pack indexing")

    receipt = replay(tmp_path, "clang++", backend)
    assert receipt["reference_scenarios"] == 64
    assert receipt["compact_scenarios"] == 16
    assert receipt["executed_scenarios"] == 64
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert compact["executed_scenarios"] == 16
    assert compact["compact_rows"] == receipt["compact_rows"]
    legacy = tmp_path / "without-pack-index-evidence.json"
    files = []
    for index, spelling in ((0, 0), (1, 0), (0, 1)):
        name = f"{index}-{spelling}-saved"
        snap = _compile_release(
            tmp_path / name, "clang++", flag, backend, index, spelling
        )
        path = tmp_path / f"{name}.json"
        save_snapshot(snap, path)
        files.append(path)
        if (index, spelling) == (0, 0):
            for fn in snap.declarations.functions:
                for param in fn.params:
                    param.resolved_pack_index_type = None
            save_snapshot(snap, legacy)

    for original, replacement, changes_alias in (
        (files[0], files[1], True),
        (files[0], files[2], False),
        (legacy, files[0], False),
    ):
        report = tmp_path / "changes.json"
        comparison = subprocess.run(
            abicheck_command("compare", original, replacement, "-o", f"json={report}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert comparison.returncode in ((4,) if changes_alias else (0, 4)), (
            comparison.stderr
        )
        changes = json.loads(report.read_text())["changes"]
        selected = [
            change
            for change in changes
            if change["kind"] == "typedef_base_changed"
            and change["symbol"] == "Selected"
        ]
        assert len(selected) == int(changes_alias)
        params = {
            change["symbol"]: change
            for change in changes
            if change["kind"] == "func_params_changed"
        }
        assert params.keys() == (PROBE_SYMBOLS if changes_alias else set())
        if changes_alias:
            assert (selected[0]["old_value"], selected[0]["new_value"]) == (
                "int",
                "long",
            )
            for shape, parameter in SHAPES.items():
                change = params[f"probe_{shape}"]
                assert change["old_value"].replace(" ", "") == parameter.format(
                    type="int"
                ).replace(" ", "")
                assert change["new_value"].replace(" ", "") == parameter.format(
                    type="long"
                ).replace(" ", "")
