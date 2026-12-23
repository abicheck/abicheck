# SPDX-License-Identifier: Apache-2.0
"""Match an unchanged client against the evidence available to the checker."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.run.c_contract_evidence import macro, variadic

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        platform.system() != "Linux" or platform.machine() != "x86_64",
        reason="SysV AMD64 machine caller",
    ),
    pytest.mark.skipif(
        not all(shutil.which(t) for t in ("gcc", "strip", "readelf", "castxml")),
        reason="requires GCC, GNU binutils and CastXML",
    ),
]


@pytest.mark.parametrize("change", [False, True])
def test_unnamed_argument_protocol_requires_a_client(
    tmp_path: Path, change: bool
) -> None:
    row = variadic(tmp_path, "castxml", change=change)
    assert row["old_client"] == [17, 29 if change else 17]
    assert set(row["reports"]) == {"L2", "L1+L2"}
    for observed in row["reports"].values():
        assert observed["verdict"] == "NO_CHANGE"
        assert "entry" in observed["scope"]


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("change", [False, True])
def test_public_macro_and_private_control(
    tmp_path: Path, change: bool, backend: str
) -> None:
    if backend == "clang" and not shutil.which("clang"):
        pytest.skip("requires Clang")
    row = macro(tmp_path, backend, change=change)
    control = "COMPATIBLE_WITH_RISK" if backend == "castxml" else "NO_CHANGE"
    assert row == {
        "old_client": [17, 17],
        "compiles": [True, not change],
        "L2": "NO_CHANGE",
        "L4": "API_BREAK" if change else control,
    }
