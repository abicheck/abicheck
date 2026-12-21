# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import os
import platform
import shutil
from pathlib import Path

import pytest

from abiforge.run.rattle_ffi import module, run


def test_external_module(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".bazelversion").write_text("9.0.0")
    module(tmp_path, root)
    assert json.dumps(str(root.resolve())) in (tmp_path / "MODULE.bazel").read_text()
    assert 'cc_deps=[":loader"]' in (tmp_path / "BUILD.bazel").read_text()
    assert (
        "bridge(Pair { a: 1, b: 2 }, receive)" in (tmp_path / "src/main.rt").read_text()
    )


@pytest.mark.integration
@pytest.mark.parametrize("rattle", [False, True])
def test_frozen_consumer(tmp_path, rattle):
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or not all(map(shutil.which, ("gcc", "castxml")))
    ):
        pytest.skip("requires Linux AMD64 with GCC and CastXML")
    if rattle and not os.environ.get("RATTLE_ROOT"):
        pytest.skip("set RATTLE_ROOT to a configured Rattle Bazel module")
    row = run(tmp_path, Path(os.environ["RATTLE_ROOT"]) if rattle else None)
    expected = {"c_control": [12, 21]}
    if rattle:
        expected["rattle"] = [12, 21]
    assert row == dict(
        clients=expected,
        verdict="BREAKING",
        exit=4,
        fields=[["Pair", "a", "0", "64"], ["Pair", "b", "64", "0"]],
    )
