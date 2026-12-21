# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil

import pytest

from abiforge.run.source_twins import FORMS, header, run


@pytest.mark.parametrize("form", FORMS)
def test_only_the_control_moves_value(form):
    assert header(form, True).replace("int inserted;", "") == header(form)
    assert "int inserted;" not in header(form)


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not shutil.which("castxml")
    or not shutil.which("g++"),
    reason="Linux C++ headers",
)
def test_native_twins(tmp_path):
    cases = run(tmp_path, "g++", ("plain", "alias", "array"))
    assert len(cases) == 6
    assert all(row["agree"] for row in cases), cases
    assert [row["observed"] for row in cases] == [11, 15] * 3
    assert all(row["exit"] == 4 for row in cases[1::2])
