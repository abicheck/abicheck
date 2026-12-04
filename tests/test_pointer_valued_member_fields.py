"""Check exact compiler types for parameters selecting pointer-valued data members."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pointer_valued_member_fields import (
    EXPORT,
    Release,
    Spelling,
    build,
    parameter_type,
    replay,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("indirection", ["", "&"], ids=["value", "lvalue"])
def test_pointer_valued_member_field_schedule(
    tmp_path: Path, backend: str, indirection: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    reduced = tmp_path / "compact"
    reduced.mkdir()
    full = replay(tmp_path, "clang++", "c++20", backend, indirection)
    compact = replay(reduced, "clang++", "c++20", backend, indirection, reduced=True)
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("indirection", ["", "&"], ids=["value", "lvalue"])
def test_pointer_valued_member_fields_live_and_saved(
    tmp_path: Path, backend: str, indirection: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    before = Release(False, False, Spelling.DIRECT)
    after = Release(False, True, Spelling.DIRECT)
    old, new = tmp_path / "old", tmp_path / "new"
    for root, release in ((old, before), (new, after)):
        snapshot = build(root, "clang++", "c++20", backend, release, indirection)
        save_snapshot(snapshot, root / "snapshot.json")
    for left, right, a, b in ((old, new, before, after), (new, old, after, before)):
        live = [
            left / "libprobe.so",
            right / "libprobe.so",
            "-H",
            f"old={left / 'api.hpp'}",
            "-H",
            f"new={right / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            "compile.std=c++20",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [left / "snapshot.json", right / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = left / f"{route}.json"
            proc = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert proc.returncode == 4, proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == "BREAKING"
            assert [
                (row["kind"], row["symbol"], row["old_value"], row["new_value"])
                for row in report["changes"]
            ] == [
                (
                    "func_params_changed",
                    EXPORT,
                    parameter_type(a, indirection),
                    parameter_type(b, indirection),
                )
            ]
