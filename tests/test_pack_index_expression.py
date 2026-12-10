"""The compiler and checker must agree on a direct C++26 pack projection."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.pack_index_expression import build, replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_pack_index_expression_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontends")
    resolved_std = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if resolved_std is None:
        pytest.skip("clang++ cannot select C++26")
    flag = f"-std={resolved_std}"
    macros = run(["clang++", flag, "-dM", "-E", "-x", "c++", "-"], tmp_path, "").stdout
    if "#define __cpp_pack_indexing " not in macros:
        pytest.skip("clang++ lacks C++26 pack indexing")
    if backend == "castxml":
        # castxml emulates the host GNU compiler, which must accept the flag too.
        probe = (
            None
            if shutil.which("g++") is None
            else subprocess.run(
                ["g++", flag, "-fsyntax-only", "-x", "c++", "-"],
                input="",
                capture_output=True,
                text=True,
                check=False,
            )
        )
        if probe is None or probe.returncode != 0:
            pytest.skip(f"castxml's emulated g++ cannot select {flag}")

    reference = replay(tmp_path, "clang++", backend)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert reference["executed_scenarios"] == 32
    assert compact["executed_scenarios"] == 5
    assert compact["compact_rows"] == reference["compact_rows"]

    originals = []
    for index, spelling in ((0, 0), (1, 0), (0, 1)):
        directory = tmp_path / f"saved-{index}-{spelling}"
        snap = build(directory, "clang++", flag, backend, index, spelling)
        path = directory / "snapshot.json"
        save_snapshot(snap, path)
        originals.append(path)
    snap.pack_index_constant_values = None
    legacy = directory / "legacy.json"
    save_snapshot(snap, legacy)

    for old, new, expected in (
        (originals[0], originals[1], [("fixture::distinct", "7", "11")]),
        (originals[0], originals[2], []),
        (legacy, originals[2], []),
    ):
        report = tmp_path / "report.json"
        comparison = subprocess.run(
            abicheck_command("compare", old, new, "-o", f"json={report}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert comparison.returncode == (2 if expected else 0), comparison.stderr
        changes = json.loads(report.read_text())["changes"]
        assert [
            (change["symbol"], change["old_value"], change["new_value"])
            for change in changes
            if change["kind"] == "constant_changed"
        ] == expected
