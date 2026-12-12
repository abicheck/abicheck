# SPDX-License-Identifier: Apache-2.0
"""Use the same generated C ABI witnesses against the two header frontends."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abiforge.model.c_abi_l2_inventory import OBLIGATIONS
from abiforge.run.c_abi_l2 import FAMILIES, run


def test_linux_c_abi_l2_families_have_abi_obligations() -> None:
    mapped = [
        family for obligation in OBLIGATIONS.values() for family in obligation.families
    ]
    assert len(set(mapped)) == len(mapped)
    assert set(FAMILIES) == set(mapped)


def _need_tool(message: str) -> None:
    if (
        os.environ.get("ABICHECK_REQUIRE_C_ABI_L2") == "1"
        or os.environ.get("GITHUB_ACTIONS") == "true"
    ):
        pytest.fail(message)
    pytest.skip(message)


@pytest.mark.integration
@pytest.mark.skipif(
    (sys.platform, platform.machine()) != ("linux", "x86_64"),
    reason="ABI witnesses require native Linux x86-64",
)
@pytest.mark.parametrize("frontend", ["clang", "castxml"])
@pytest.mark.parametrize("family", tuple(FAMILIES))
def test_c_abi_l2_witnesses(tmp_path: Path, frontend: str, family: str) -> None:
    tools = {"clang", frontend}
    if family == "dependency_record":
        tools.add("c++")
    if family == "dependency_weak_version":
        tools.add("readelf")
    if family == "fortran_bridge":
        tools.add("gfortran")
    for tool in tools:
        if not shutil.which(tool):
            _need_tool(f"requires {tool}")
    if family == "go_bridge":
        go = shutil.which("go")
        if not go or not subprocess.run(
            [go, "version"], capture_output=True, check=False
        ).stdout.startswith(b"go version "):
            _need_tool("requires the Go compiler")
    receipt = run(tmp_path, frontend, (family,))
    assert set(receipt["cases"]) == {
        f"{family}/{variant}" for variant in ("old", *FAMILIES[family])
    }
    assert receipt["inventory"]["tested_families"] == [family]

    char_roots = {
        "plain_char_array_option": {"entry", "table"},
        "plain_char_callback_option": {"entry", "hook"},
    }
    if family in char_roots:
        report = json.loads((tmp_path / family / "break" / "report.json").read_text())
        char = next(
            change
            for change in report["changes"]
            if change["kind"] == "char_signedness_changed"
        )
        assert char_roots[family] <= set(char["affected_symbols"])
