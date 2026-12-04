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
    SIGNATURE_CHANGE,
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
@pytest.mark.parametrize("shape", ["scalar", "array", "method"])
def test_member_pointer_qualifier_alias_schedule(
    tmp_path: Path, backend: str, shape: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_path = tmp_path / "compact"
    compact_path.mkdir()
    shapes = {"array_member": shape == "array", "method_member": shape == "method"}
    reference = replay(tmp_path, "clang++", "c++20", backend, **shapes)
    compact = replay(
        compact_path,
        "clang++",
        "c++20",
        backend,
        reduced=True,
        **shapes,
    )
    states = 4 if shape == "method" else 2
    assert (reference["compiled_releases"], reference["executed_scenarios"]) == (
        states * 3,
        (states * 3) ** 2,
    )
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (
        states,
        states**2,
    )
    assert reference["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param(Release(False), Release(True), id="scalar"),
        pytest.param(
            Release(False, array_extent=2), Release(True, array_extent=2), id="array"
        ),
        pytest.param(
            Release(False, method_const=True),
            Release(True, method_const=True),
            id="method-pointer",
        ),
        pytest.param(
            Release(False, method_const=False),
            Release(False, method_const=True),
            id="method-receiver",
        ),
        pytest.param(
            Release(False, method_const=False),
            Release(True, method_const=True),
            id="method-joint",
        ),
    ],
)
def test_member_pointer_qualifier_alias_live_and_saved(
    tmp_path: Path,
    backend: str,
    first: Release,
    second: Release,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    left, right = tmp_path / "left", tmp_path / "right"
    for path, release in ((left, first), (right, second)):
        snapshot = build(path, "clang++", "c++20", backend, release)
        save_snapshot(snapshot, path / "snapshot.json")
    for old, new, before, after in (
        (left, right, first, second),
        (right, left, second, first),
    ):
        if before.method_const != after.method_const:
            kind, verdict, code = SIGNATURE_CHANGE, "BREAKING", 4
        elif before.qualified:
            kind, verdict, code = QUALIFIER_CHANGE, "API_BREAK", 2
        else:
            kind, verdict, code = QUALIFIER_ADDITION, "COMPATIBLE_WITH_RISK", 0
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
                    parameter_type(before),
                    parameter_type(after),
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
