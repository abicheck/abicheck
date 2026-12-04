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
    Variation,
    build,
    parameter_type,
    replay,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang

REPLAYS = [
    pytest.param(Variation.OWNER, "", id="owner-value"),
    pytest.param(Variation.OWNER, "&", id="owner-lvalue"),
    pytest.param(Variation.DEPTH, "", id="depth-value"),
    pytest.param(Variation.DEPTH, "&", id="depth-lvalue"),
    pytest.param(Variation.QUALIFICATION, "", id="qualification-value"),
    pytest.param(Variation.QUALIFICATION, "&", id="qualification-lvalue"),
    pytest.param(Variation.QUALIFICATION, "const &", id="qualification-const-lvalue"),
    pytest.param(Variation.CALLBACK, "", id="callback-value"),
    pytest.param(Variation.CALLBACK, "&", id="callback-lvalue"),
]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("variation", "indirection"), REPLAYS)
def test_pointer_valued_member_field_schedule(
    tmp_path: Path,
    backend: str,
    indirection: str,
    variation: Variation,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    reduced = tmp_path / "compact"
    reduced.mkdir()
    full = replay(
        tmp_path, "clang++", "c++20", backend, indirection, variation=variation
    )
    compact = replay(
        reduced,
        "clang++",
        "c++20",
        backend,
        indirection,
        reduced=True,
        variation=variation,
    )
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("variation", "indirection"), REPLAYS)
def test_pointer_valued_member_fields_live_and_saved(
    tmp_path: Path,
    backend: str,
    indirection: str,
    variation: Variation,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    before = Release(False, False, Spelling.DIRECT)
    after = Release(
        variation is not Variation.OWNER,
        variation is not Variation.DEPTH,
        Spelling.DIRECT,
    )
    old, new = tmp_path / "old", tmp_path / "new"
    for root, release in ((old, before), (new, after)):
        snapshot = build(
            root,
            "clang++",
            "c++20",
            backend,
            release,
            indirection,
            variation=variation,
        )
        save_snapshot(snapshot, root / "snapshot.json")
    for left, right, a, b in ((old, new, before, after), (new, old, after, before)):
        widens = a == before and indirection != "&"
        if variation is Variation.QUALIFICATION:
            verdict, exit_code = (
                ("COMPATIBLE_WITH_RISK", 0) if widens else ("API_BREAK", 2)
            )
        else:
            verdict, exit_code = "BREAKING", 4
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
            assert proc.returncode == exit_code, proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == verdict
            (change,) = report["changes"]
            if variation is not Variation.QUALIFICATION:
                assert change["kind"] == "func_params_changed"
            elif widens:
                assert change["kind"] == "param_pointee_qualifier_added"
            else:
                assert change["kind"] == "param_pointee_qualifier_changed"
            assert (change["symbol"], change["old_value"], change["new_value"]) == (
                EXPORT,
                parameter_type(a, indirection, variation=variation),
                parameter_type(b, indirection, variation=variation),
            )
