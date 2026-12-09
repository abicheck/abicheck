# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for stored binary-depth callable signatures."""

import shutil

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.dwarf_callable_signatures import replay
from abiforge.run.toolchains import std_flag_for_driver


@pytest.mark.integration
def test_binary_depth_keeps_callable_types_through_storage(tmp_path):
    compiler = shutil.which("clang")
    if (
        compiler is None
        or std_flag_for_driver(compiler, STANDARD_BY_NAME["c23"]) is None
    ):
        pytest.skip("requires a C23 Clang compiler")
    comparisons = replay(tmp_path, compiler)["comparisons"]
    assert comparisons["projected"] == comparisons["binary"]
    assert comparisons["mixed"] == comparisons["binary"]
    assert comparisons["legacy"]["findings"] == []
