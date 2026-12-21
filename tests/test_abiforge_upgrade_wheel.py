# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import os
import platform
from pathlib import Path

import pytest

from abiforge.run import linux_calibration, upgrade_wheel

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        (platform.system(), platform.machine()) != ("Linux", "x86_64")
        or not os.getenv("ABIFORGE_NUMPY_PYTHON"),
        reason="requires Linux x86-64 and a wheel build interpreter with NumPy",
    ),
]


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_frozen_extension(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LDFLAGS", f"-Wl,--rpath={tmp_path}/python/lib")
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


def test_embedded_old_provider_cannot_mask_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = os.environ["ABIFORGE_NUMPY_PYTHON"]
    old = tmp_path / "old"
    hidden = tmp_path / "hidden"
    linux_calibration._build(old, upgrade_wheel._BASE)
    linux_calibration._build(
        hidden, upgrade_wheel._BASE, extra_flags=("-fvisibility=hidden",)
    )
    # DT_RPATH outranks LD_LIBRARY_PATH. This would turn a real missing
    # import into apparent success by continuing to load the original.
    monkeypatch.setenv("LDFLAGS", f"-Wl,--disable-new-dtags,--rpath={old}")
    upgrade_wheel._freeze(tmp_path, python)
    assert upgrade_wheel._replay(old, python)["result"] == [42, 17]
    with pytest.raises(ValueError, match="unexpected libpilot.so binding"):
        upgrade_wheel._replay(hidden, python)
