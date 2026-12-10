# SPDX-License-Identifier: Apache-2.0
"""Native bitcode comparison through both CLI operand paths."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.extract.llvm_bitcode import _library_candidates
from abicheck.storage.llvm_bitcode_facts import decode_llvm_bitcode
from abiforge.run.llvm_bitcode import SPIR_VISIBILITY, replay, replay_imports


def test_llvm_global_layout_is_optional_in_stored_records() -> None:
    stored = {
        "target": "x86_64-unknown-linux-gnu",
        "data_layout": "e-p:64:64-i64:64",
        "definitions": {},
        "globals": {"storage": ["i64", False, 0, 0, 0, 0, 0]},
    }
    legacy = decode_llvm_bitcode(stored)
    current = decode_llvm_bitcode(
        {**stored, "global_layouts": {"storage": [8, 8, "i64"]}}
    )
    assert legacy.globals == current.globals
    assert legacy.global_layouts is None
    assert current.global_layouts == {"storage": (8, 8, "i64")}


@pytest.mark.integration
def test_spir_import_abi_live_and_stored(tmp_path: Path) -> None:
    assembler = shutil.which("llvm-as")
    if assembler is None or not _library_candidates():
        pytest.skip("requires llvm-as and a matching libLLVM")
    rows = replay_imports(tmp_path, assembler)
    assert set(rows) == {"live", "stored"}
    assert all(row["matches"] for row in rows.values()), rows
    old_path = tmp_path / "old.json"
    legacy = json.loads(old_path.read_text())
    binary = legacy["sections"]["binary"]["extensions"]["abicheck.llvm_bitcode"]
    assert set(binary.pop("declarations")) == {"device_dependency", "unused_dependency"}
    assert binary.pop("referenced_declarations") == ["device_dependency"]
    assert not binary.get("declaration_layouts")
    imports = binary.pop("global_imports")
    assert set(imports["objects"]) == {"device_state", "unused_state"}
    assert imports["objects"]["device_state"][:4] == ["[2 x i32]", False, 4, 1]
    assert imports["layouts"]["device_state"][:2] == [8, 4]
    assert imports["referenced"] == ["device_state"]
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps(legacy))
    checked = CliRunner().invoke(
        main, ["compare", str(legacy_path), str(tmp_path / "new.json")]
    )
    assert checked.exit_code == 0, checked.output


@pytest.mark.integration
def test_llvm_function_abi_live_and_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assembler = shutil.which("llvm-as")
    if assembler is None or not _library_candidates():
        pytest.skip("requires llvm-as and a matching libLLVM")
    rows = replay(tmp_path, assembler)
    assert set(rows) == {"live", "stored"}
    assert all(row["matches"] for row in rows.values()), rows
    old_path = tmp_path / "old.json"
    legacy = json.loads(old_path.read_text())
    binary = legacy["sections"]["binary"]["extensions"]["abicheck.llvm_bitcode"]
    assert (
        binary.pop("integer_initializers")["constant_value"]
        == "i128 18446744073709551616"
    )
    literals = binary.pop("literal_initializers")
    assert literals["floating_value"] == "double 0x7FF8000000000001"
    assert literals["mutable_literal"] == "i32 1"
    assert "symbolic_initializer" not in literals
    symbolic = binary.pop("symbolic_initializers")
    assert symbolic["symbolic_initializer"] == "ptr @set"
    assert "addrspacecast (ptr addrspace(1) @cast_target" in symbolic["offload"]
    assert "message old" not in symbolic["message_only"]
    assert "nested_sret" in binary.pop("callable_layouts")
    assert len(binary["definitions"]["nested_sret"][1][0]) == 2
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps(legacy))
    checked = CliRunner().invoke(main, ["compare", str(legacy_path), str(old_path)])
    assert checked.exit_code == 0, checked.output
    monkeypatch.setenv("ABICHECK_LLVM_LIBRARY", str(tmp_path / "missing-libLLVM"))
    failed = CliRunner().invoke(
        main, ["dump", str(tmp_path / "old.bc"), "-o", str(tmp_path / "invalid.json")]
    )
    assert failed.exit_code != 0 and "missing-libLLVM" in failed.output, failed.output


@pytest.mark.integration
def test_spir_hidden_visibility_retains_module_linkage(tmp_path: Path) -> None:
    assembler = shutil.which("llvm-as")
    if assembler is None or not _library_candidates():
        pytest.skip("requires llvm-as and a matching libLLVM")
    bitcode = []
    for side, source in SPIR_VISIBILITY.items():
        module = tmp_path / f"{side}.ll"
        module.write_text(source)
        compiled = module.with_suffix(".bc")
        subprocess.run([assembler, str(module), "-o", str(compiled)], check=True)
        bitcode.append(compiled)
    output = tmp_path / "compare.json"
    result = CliRunner().invoke(
        main, ["compare", *map(str, bitcode), "-o", f"json={output}"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(output.read_text())["changes"] == []
