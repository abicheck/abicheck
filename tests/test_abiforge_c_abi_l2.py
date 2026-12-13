# SPDX-License-Identifier: Apache-2.0
"""Use the same generated C ABI witnesses against the two header frontends."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from abiforge.model.c_abi_l2_inventory import OBLIGATIONS
from abiforge.run.c_abi_l2 import FAMILIES, frontend_families, native_glibc_version, run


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
    native_glibc_version() is None,
    reason="ABI witnesses require native glibc Linux x86-64 LP64",
)
@pytest.mark.parametrize(
    ("family", "frontend"),
    [
        (family, frontend)
        for frontend in ("clang", "castxml", "gcc")
        for family in frontend_families(frontend)
    ],
)
def test_c_abi_l2_witnesses(tmp_path: Path, frontend: str, family: str) -> None:
    tools = {frontend} if frontend == "gcc" else {"clang", frontend}
    if frontend == "gcc":
        from abicheck.errors import SnapshotError
        from abicheck.extract.headers.gcc.discovery import find_plugin, resolve_compiler

        try:
            find_plugin(resolve_compiler("gcc"), "c")
        except SnapshotError as exc:
            _need_tool(str(exc))
    if family == "dependency_record":
        tools.add("c++")
    if family in {
        "dependency_weak_version",
        "dependency_weak_version_interpose",
        "tls_model",
        "tls_desc",
        "tls_symbol_kind",
    }:
        tools.add("readelf")
    if family == "tls_desc":
        tools.add("gcc")
    if family in {"fortran_bridge", "fortran_descriptor"}:
        tools.add("gfortran")
    if family == "rust_bridge":
        tools.update(("rustc", "cbindgen"))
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
    assert receipt["abi"] == "sysv-amd64-lp64"
    assert receipt["libc"] == native_glibc_version()
    assert set(receipt["cases"]) == {
        f"{family}/{variant}" for variant in ("old", *FAMILIES[family])
    }
    assert receipt["inventory"]["tested_families"] == [family]

    char_roots = {
        "plain_char_array_option": {"entry", "table"},
        "plain_char_callback_option": {"entry", "hook"},
        "plain_char_inline_callback_result": {"factory"},
        "plain_char_callback_array_option": {"packet"},
    }
    if family in char_roots:
        report = json.loads((tmp_path / family / "break" / "report.json").read_text())
        char = next(
            change
            for change in report["changes"]
            if change["kind"] == "char_signedness_changed"
        )
        assert char_roots[family] <= set(char["affected_symbols"])
