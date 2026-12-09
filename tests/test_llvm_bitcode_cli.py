# SPDX-License-Identifier: Apache-2.0
"""Native bitcode comparison through both CLI operand paths."""

import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.extract.llvm_bitcode import _library_candidates
from abiforge.run.llvm_bitcode import replay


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
