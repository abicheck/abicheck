# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from abiforge.run.abi3_wheels import run_campaign


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="abi3 wheel campaign uses ELF")
def test_wheel_findings_match_the_cpython_import_oracle(tmp_path: Path) -> None:
    build = os.getenv("ABIFORGE_ABI3_BUILD_PYTHON")
    floor = os.getenv("ABIFORGE_ABI3_FLOOR_PYTHON")
    if not (build and floor):
        pytest.skip("provide the campaign's CPython 3.12 and 3.9 executables")

    root = tmp_path / "campaign"
    results = run_campaign(root, Path(build), Path(floor))
    assert [(row["case"], row["status"]) for row in results] == [
        ("compatible", "passed"),
        ("symbol-above-floor", "passed"),
        ("symbol-outside-stable-abi", "passed"),
    ]
    assert results[0]["findings"] == []
    assert results[1]["findings"] == [
        ("abi3_second/_core.abi3.so", "PyType_GetName (added 3.11)")
    ]
    assert [
        symbol for _, symbol in results[2]["findings"] if symbol != "cpython-312"
    ] == ["PyUnicode_AsUTF8"]
    assert len(list(root.glob("*/wheels/*.whl"))) == 3
    assert (root / "summary.json").is_file()
