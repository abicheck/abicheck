# SPDX-License-Identifier: Apache-2.0
"""The Linux C17 witnesses must reject a swapped release and control."""

from __future__ import annotations

import platform
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from abiforge.model.calibration import Pair
from abiforge.run.calibration_nested import callback_pair, nested_pair


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not shutil.which("gcc"),
    reason="requires Linux x86-64 GCC",
)
@pytest.mark.parametrize("generate", [nested_pair, callback_pair])
@pytest.mark.parametrize("broken", [False, True])
def test_swapped_witness_rejected(
    tmp_path: Path, generate: Callable[[bool], Pair], broken: bool
) -> None:
    pair = generate(broken)
    old, new = tmp_path / "old", tmp_path / "new"
    for directory, source in ((old, pair.old), (new, pair.new)):
        directory.mkdir()
        (directory / "api.h").write_text(source.header, encoding="utf-8")
    assert pair.witness(old, new)
    with pytest.raises(subprocess.CalledProcessError):
        generate(not broken).witness(old, new)
