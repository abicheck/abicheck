# SPDX-License-Identifier: Apache-2.0
"""Use the same generated C ABI witnesses against the two header frontends."""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abiforge.run.c_abi_l2 import FAMILIES, run


@pytest.mark.integration
@pytest.mark.skipif(
    (sys.platform, platform.machine()) != ("linux", "x86_64"),
    reason="ABI witnesses require native Linux x86-64",
)
@pytest.mark.parametrize("frontend", ["clang", "castxml"])
@pytest.mark.parametrize("family", tuple(FAMILIES))
def test_c_abi_l2_witnesses(tmp_path: Path, frontend: str, family: str) -> None:
    for tool in {"clang", frontend} | (
        {"c++"} if family == "dependency_record" else set()
    ):
        if not shutil.which(tool):
            pytest.skip(f"requires {tool}")
    if family == "go_bridge":
        go = shutil.which("go")
        if not go or not subprocess.run(
            [go, "version"], capture_output=True, check=False
        ).stdout.startswith(b"go version "):
            pytest.skip("requires the Go compiler")
    receipt = run(tmp_path, frontend, (family,))
    assert set(receipt["cases"]) == {
        f"{family}/{variant}" for variant in ("old", *FAMILIES[family])
    }
