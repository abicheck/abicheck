# SPDX-License-Identifier: Apache-2.0
"""Replay the ABIForge bitcode oracle against a compiler-generated device module."""

import shutil
import subprocess

import pytest

from abiforge.run.llvm_bitcode_oracle import cross_check


@pytest.mark.integration
@pytest.mark.parametrize("reader", ["llvm-link", "llvm-dis"])
def test_bitcode_oracle_names_device_kernel_and_distinguishes_invalid_input(
    tmp_path, reader
):
    if any(shutil.which(tool) is None for tool in ("clang", reader)):
        pytest.skip(f"requires clang and {reader}")
    options = {"llvm_dis": reader} if reader == "llvm-dis" else {}
    bitcode = tmp_path / "kernel.bc"
    subprocess.run(
        [
            "clang",
            "--target=spir64-unknown-unknown",
            "-x",
            "cl",
            "-cl-std=CL2.0",
            "-emit-llvm",
            "-c",
            "-",
            "-o",
            str(bitcode),
        ],
        input="__kernel void advance(__global int *x) { x[0] += 1; }",
        text=True,
        check=True,
    )
    result = cross_check(bitcode, tmp_path / "valid", **options)
    assert result["status"] == "agreed"
    assert result["kernels"] == ["advance"]
    assert "advance" in result["functions"]
    assert result["target"] == "spir64-unknown-unknown"

    bitcode.write_bytes(b"BC\xc0\xde")
    invalid = cross_check(bitcode, tmp_path / "invalid", **options)
    assert invalid["status"] == "incomplete"
    assert invalid["tools"]["clang"]["status"] == "refused"
    assert invalid["tools"][reader.replace("-", "_")]["status"] in {
        "refused",
        "unparsed",
    }
    assert "functions" not in invalid
