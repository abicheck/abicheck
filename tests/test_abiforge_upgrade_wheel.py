# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import os
import platform
from pathlib import Path

import pytest

from abiforge.run import upgrade_wheel


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not os.getenv("ABIFORGE_NUMPY_PYTHON"),
    reason="requires Linux x86-64 and a wheel build interpreter with NumPy",
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_frozen_extension(tmp_path: Path, backend: str) -> None:
    report = upgrade_wheel.audit(tmp_path, os.environ["ABIFORGE_NUMPY_PYTHON"], backend)
    upgrade_wheel.validate(report)
    cases = report["cases"]
    case = cases["reordered"]
    other = next(f for f in case["findings"] if f["field_name"] == "tag")
    with pytest.raises(ValueError, match="diagnosis"):
        upgrade_wheel.validate(
            {**report, "cases": {**cases, "reordered": {**case, "findings": [other]}}}
        )
    with pytest.raises(ValueError, match="effect"):
        upgrade_wheel.validate({**report, "cases": {**cases, "hidden": case}})
    with pytest.raises(ValueError, match="control"):
        upgrade_wheel.validate({**report, "cases": {**cases, "wrapper": case}})
