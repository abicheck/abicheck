# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for stored binary-depth callable signatures."""

import shutil
import sys

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.dwarf_callable_signatures import replay
from abiforge.run.dwarf_object_signatures import replay as replay_objects
from abiforge.run.dwarf_structor_variants import replay as replay_structors
from abiforge.run.toolchains import std_flag_for_driver

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="requires ELF with embedded DWARF"
)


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


@pytest.mark.integration
@pytest.mark.known_gap_canary
def test_binary_depth_keeps_declared_object_types_and_alignment(tmp_path):
    compiler = shutil.which("clang")
    if compiler is None:
        pytest.skip("requires Clang")
    comparisons = replay_objects(tmp_path, compiler)["comparisons"]
    assert comparisons["headers"] == comparisons["binary"]
    assert comparisons["mixed"] == comparisons["binary"]


@pytest.mark.integration
def test_abstract_destructor_is_not_reported_as_an_emitted_variant(tmp_path):
    compiler = shutil.which("g++")
    if compiler is None or shutil.which("readelf") is None:
        pytest.skip("requires GCC and GNU readelf")
    assert replay_structors(tmp_path, compiler)["findings"] == ["func_added"]
