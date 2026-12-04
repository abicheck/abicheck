"""Keep true parameter changes when normalizing member-pointer references."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.model import ParamKind
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.member_pointer_reference_aliases import (
    Release,
    Spelling,
    build,
    expected_changes,
    expected_types,
    replay,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_member_pointer_reference_alias_schedule(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    reduced = tmp_path / "reduced"
    reduced.mkdir()
    full = replay(tmp_path, "clang++", "c++17", backend)
    compact = replay(reduced, "clang++", "c++17", backend, reduced=True)
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("standard", ["c++17", "c++20"])
def test_member_pointer_reference_aliases_live_and_saved(
    tmp_path: Path, backend: str, standard: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old_release = Release(False, False)
    comparisons = {
        "old": old_release,
        "referent_alias": Release(False, False, Spelling.MEMBER_POINTER_ALIAS),
        "direct": Release(False, False, Spelling.DIRECT),
        "field": Release(True, False, Spelling.DIRECT),
        "method": Release(False, True),
        "both": Release(True, True, Spelling.DIRECT),
    }
    for name, release in comparisons.items():
        root = tmp_path / name
        snapshot = build(root, "clang++", standard, backend, release)
        types = expected_types(release)
        assert {
            fn.mangled: (
                fn.params[0].resolved_member_pointer_reference
                or fn.params[0].resolved_member_pointer_type
            )
            for fn in snapshot.declarations.functions
            if fn.mangled in types
        } == types
        for fn in (
            "invoke_callback_factory",
            "invoke_callback_reference",
            "invoke_callback_reference_argument",
        ):
            parameter = snapshot.function_map[fn].params[0]
            assert (parameter.kind, parameter.pointer_depth) == (ParamKind.REFERENCE, 0)
        array_value = snapshot.function_map["read_named_array_value"].params[0]
        assert (array_value.kind, array_value.pointer_depth) == (ParamKind.POINTER, 0)
        scalar_value = snapshot.function_map["read_named_scalar_value"].params[0]
        assert (scalar_value.kind, scalar_value.pointer_depth) == (ParamKind.POINTER, 0)
        assert scalar_value.member_pointer_owner == (
            "control::D" if release.method else "api::D"
        )
        indirect = snapshot.function_map["read_named_scalar_indirect"].params[0]
        assert (indirect.kind, indirect.pointer_depth) == (ParamKind.POINTER, 1)
        assert indirect.member_pointer_owner == scalar_value.member_pointer_owner
        earlier = snapshot.function_map["earlier_element"].params[0]
        assert earlier.resolved_member_pointer_reference in (
            None,
            "const element::Record (api::D::*const &)[2]",
        )
        method = snapshot.function_map["earlier_method"].params[0]
        assert method.resolved_member_pointer_reference in (
            None,
            expected_types(Release(False, False))["invoke_named"],
        )
        stored_path = root / "snapshot.json"
        save_snapshot(snapshot, stored_path)
        transport_type = types["invoke_callback_transport"]
        expected_transport = (
            (ParamKind.REFERENCE, 0, transport_type, None)
            if release.field
            else (ParamKind.POINTER, 0, None, transport_type)
        )
        for operand in (snapshot, load_snapshot(stored_path)):
            transport = operand.function_map["invoke_callback_transport"].params[0]
            assert (
                transport.kind,
                transport.pointer_depth,
                transport.resolved_member_pointer_reference,
                transport.resolved_member_pointer_type,
            ) == expected_transport

    old = tmp_path / "old"
    old_types = expected_types(old_release)
    for name, release in comparisons.items():
        if name == "old":
            continue
        new = tmp_path / name
        next_types = expected_types(release)
        changed = expected_changes(old_release, release)
        expected = {fn: (old_types[fn], next_types[fn]) for fn in changed}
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
            f"compile.std={standard}",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [old / "snapshot.json", new / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = new / f"{route}.json"
            proc = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert proc.returncode == (4 if expected else 0), proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == ("BREAKING" if expected else "NO_CHANGE")
            assert all(
                row["kind"] != "param_pointer_level_changed"
                for row in report["changes"]
            )
            assert {
                row["symbol"]: (row["old_value"], row["new_value"])
                for row in report["changes"]
                if row["kind"] == "func_params_changed"
            } == expected
