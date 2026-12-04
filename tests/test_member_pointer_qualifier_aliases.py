"""Check how a frozen API client observes a member-pointer alias qualifier."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_qualifier_aliases import (
    EXPORT,
    QUALIFIER_ADDITION,
    QUALIFIER_CHANGE,
    Release,
    build,
    parameter_type,
    replay,
    source_client_accepts,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("array_member", [False, True], ids=["scalar", "array"])
def test_member_pointer_qualifier_alias_schedule(
    tmp_path: Path, backend: str, array_member: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_path = tmp_path / "compact"
    compact_path.mkdir()
    reference = replay(tmp_path, "clang++", "c++20", backend, array_member=array_member)
    compact = replay(
        compact_path,
        "clang++",
        "c++20",
        backend,
        array_member=array_member,
        reduced=True,
    )
    assert (reference["compiled_releases"], reference["executed_scenarios"]) == (6, 36)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (2, 4)
    assert reference["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("extent", [None, 2], ids=["scalar", "array"])
def test_member_pointer_qualifier_alias_live_and_saved(
    tmp_path: Path, backend: str, extent: int | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    left, right = tmp_path / "mutable", tmp_path / "const"
    for path, qualified in ((left, False), (right, True)):
        snapshot = build(
            path, "clang++", "c++20", backend, Release(qualified, array_extent=extent)
        )
        save_snapshot(snapshot, path / "snapshot.json")
    for old, new, qualified, kind, verdict, code in (
        (left, right, False, QUALIFIER_ADDITION, "COMPATIBLE_WITH_RISK", 0),
        (right, left, True, QUALIFIER_CHANGE, "API_BREAK", 2),
    ):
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
            "compile.std=c++20",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [old / "snapshot.json", new / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = old / f"{route}.json"
            proc = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert proc.returncode == code, proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == verdict
            assert [
                (row["kind"], row["symbol"], row["old_value"], row["new_value"])
                for row in report["changes"]
            ] == [
                (
                    kind.lower(),
                    EXPORT,
                    parameter_type(Release(qualified, array_extent=extent)),
                    parameter_type(Release(not qualified, array_extent=extent)),
                )
            ]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_array_member_pointer_qualification_keeps_bound_change(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old = Release(False, array_extent=2)
    new = Release(True, array_extent=3)
    left, right = tmp_path / "old", tmp_path / "new"
    before = build(left, "clang++", "c++20", backend, old)
    after = build(right, "clang++", "c++20", backend, new)
    result = CHECKER.judge(before, after)
    assert result.verdict == "BREAKING"
    assert [
        (finding.kind, finding.old_value, finding.new_value)
        for finding in result.findings
        if finding.symbol == EXPORT
    ] == [("FUNC_PARAMS_CHANGED", parameter_type(old), parameter_type(new))]
    assert not source_client_accepts(right, "clang++", "c++20", old, address=False)
