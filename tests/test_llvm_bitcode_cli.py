# SPDX-License-Identifier: Apache-2.0
"""Native bitcode comparison through both CLI operand paths."""

import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.extract.llvm_bitcode import _library_candidates
from abicheck.storage.llvm_bitcode_facts import decode_llvm_bitcode
from abiforge.run.llvm_bitcode import replay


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
def test_llvm_function_abi_live_and_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assembler = shutil.which("llvm-as")
    if assembler is None or not _library_candidates():
        pytest.skip("requires llvm-as and a matching libLLVM")
    rows = replay(tmp_path, assembler)
    assert set(rows) == {"live", "stored"}
    assert all(row["matches"] for row in rows.values()), rows
    monkeypatch.setenv("ABICHECK_LLVM_LIBRARY", str(tmp_path / "missing-libLLVM"))
    failed = CliRunner().invoke(
        main, ["dump", str(tmp_path / "old.bc"), "-o", str(tmp_path / "invalid.json")]
    )
    assert failed.exit_code != 0 and "missing-libLLVM" in failed.output, failed.output
