"""Measure converted calls and reads and require exact public export attribution."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.member_pointer_base_adjustment import (
    Release,
    affected,
    build,
    expected_findings,
    replay,
)
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_member_pointer_base_adjustment_schedule(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend)
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 4
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_member_pointer_base_adjustment_live_and_saved(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old, new = [tmp_path / side for side in ("old", "new")]
    before, after = Release(False, True), Release(True, False, True)
    for path, release in zip((old, new), (before, after), strict=True):
        build(path, "clang++", release)
        snap = inspect(
            path / "libprobe.so",
            path / "api.hpp",
            backend,
            ["-std=c++17"],
            castxml_compiler="clang++",
        )
        save_snapshot(snap, path / "snapshot.json")
    live = [
        old / "libprobe.so",
        new / "libprobe.so",
        "-H",
        f"old={old / 'api.hpp'}",
        "-H",
        f"new={new / 'api.hpp'}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        "compile.std=c++17",
        *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
    ]
    saved = [old / "snapshot.json", new / "snapshot.json"]
    for route, inputs in (("live", live), ("saved", saved)):
        output = tmp_path / f"{route}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        report = json.loads(output.read_text(encoding="utf-8"))
        assert report["verdict"] == "BREAKING"
        assert affected(report["changes"]) == expected_findings(before, after)
