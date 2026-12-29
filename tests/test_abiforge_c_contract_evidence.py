# SPDX-License-Identifier: Apache-2.0
"""Match an unchanged client against the evidence available to the checker."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.run.c_contract_evidence import (
    VARIADIC_SHAPES,
    VARIADIC_SOURCE_PROFILES,
    macro,
    variadic,
)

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
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("shape", VARIADIC_SHAPES)
@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("clang", "clang++")),
    reason="L4 and L5 need Clang",
)
def test_unnamed_argument_protocol_requires_a_client(
    tmp_path: Path, backend: str, change: bool, shape: str
) -> None:
    row = variadic(tmp_path, backend, change=change, shape=shape)
    old_value, changed_value = (49, 50) if shape == "format-string" else (17, 29)
    assert row["old_client"] == [old_value, changed_value if change else old_value]
    if shape != "direct" and not change:
        assert row["new_format_client"] == [255, changed_value]
    assert set(row["reports"]) == {"L2", "L1+L2", *VARIADIC_SOURCE_PROFILES}
    for profile, observed in row["reports"].items():
        detected = backend == "clang" and change and profile in VARIADIC_SOURCE_PROFILES
        assert observed["verdict"] == (
            "COMPATIBLE_WITH_RISK" if detected else "NO_CHANGE"
        )
        if detected:
            assert observed["findings"] == [
                ("source_variadic_read_type_changed", "entry", "double", "int")
            ]
        else:
            assert not observed["findings"]
        assert "entry" in observed["scope"]


@pytest.mark.skipif(shutil.which("clang") is None, reason="L4 needs Clang")
@pytest.mark.parametrize("change", [False, True])
def test_public_macro_and_private_control(tmp_path: Path, change: bool) -> None:
    row = macro(tmp_path, "castxml", change=change)
    assert row == {
        "old_client": [17, 17],
        "compiles": [True, not change],
        "L2": "API_BREAK" if change else "NO_CHANGE",
        "L4": "API_BREAK" if change else "NO_CHANGE",
    }
