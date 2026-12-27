"""The common library edits: ground truth without a checker, then three lanes.

``test_a_client_shows_what_the_edit_does`` builds each edit alone and runs the old
program, the old source and the rebuilt program; abicheck takes no part.
``test_each_lane_answers`` then judges every edit from CastXML headers, from Clang
headers and from debug info. ``test_debug_info_shows_the_break_unless_the_table_says_not`` holds the
edits excused from the last lane to what ``readelf`` prints. All three products have independent axes, so a pull
request runs a covering part of them (``tests/CLAUDE.md``, "Sparse matrix").
"""

from __future__ import annotations

import shutil

import pytest

from abiforge.checkers.abicheck import PUBLIC_DUMP_ENV
from abiforge.model.common_debug_info import (
    CLANG_UNRECORDED,
    INLINE_COPY,
    MAY_BE_HARMLESS,
    SYMBOLS_KEPT,
    UNRECORDED,
    excuse,
    matching,
)
from abiforge.model.common_seeds import STEPS
from abiforge.model.config import Toolchain, default_config
from abiforge.model.expect import kind_observable
from abiforge.operators.common import COMMON_OPERATORS
from abiforge.run import common_lanes, common_oracle
from abiforge.run.cells import CellContext
from abiforge.run.common_debug_info import recorded_difference
from tests._integration_platform import LINUX_ONLY

pytestmark = pytest.mark.integration

DRIVERS = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}
OPERATORS = {op.name: op for op in COMMON_OPERATORS}


@LINUX_ONLY
@pytest.mark.parametrize("family", tuple(DRIVERS))
@pytest.mark.parametrize("name", tuple(STEPS))
def test_a_client_shows_what_the_edit_does(name, family, tmp_path) -> None:
    seed, step = STEPS[name]
    driver = DRIVERS[family][seed.lang == "c++"]
    if shutil.which(driver) is None:
        pytest.skip(f"{driver} is not installed")
    if not common_oracle.applicable(step):
        pytest.skip(f"{name} needs {step.host_arch}")
    seen = common_oracle.observe(seed, step, driver, tmp_path)
    assert common_oracle.problem(step, seen) is None


@LINUX_ONLY
@pytest.mark.parametrize(
    "name", tuple(n for n, (_, step) in STEPS.items() if not step.compatible)
)
def test_debug_info_shows_the_break_unless_the_table_says_not(name, tmp_path) -> None:
    seed, step = STEPS[name]
    driver = DRIVERS["gcc"][seed.lang == "c++"]
    if shutil.which(driver) is None or shutil.which("readelf") is None:
        pytest.skip("needs GCC and binutils")
    if not common_oracle.applicable(step):
        pytest.skip(f"{name} needs {step.host_arch}")
    difference = recorded_difference(seed, step, driver, tmp_path)
    assert (not difference) == bool(matching(UNRECORDED, name)), difference


@LINUX_ONLY
@pytest.mark.parametrize(
    "name", tuple(n for n, (_, step) in STEPS.items() if not step.compatible)
)
def test_clang_records_the_break_unless_a_table_says_not(name, tmp_path) -> None:
    seed, step = STEPS[name]
    driver = DRIVERS["clang"][seed.lang == "c++"]
    if shutil.which(driver) is None or shutil.which("readelf") is None:
        pytest.skip("needs Clang and binutils")
    if not common_oracle.applicable(step):
        pytest.skip(f"{name} needs {step.host_arch}")
    difference = recorded_difference(seed, step, driver, tmp_path)
    if matching(MAY_BE_HARMLESS, name) or (matching(UNRECORDED, name) and difference):
        return  # Excused already, or Clang tells more than GCC does.
    stated = {**UNRECORDED, **CLANG_UNRECORDED}
    assert (not difference) == bool(matching(stated, name)), difference


def _symbols_can_show(name: str) -> bool:
    """Whether a lane of symbols alone would owe a finding for *name*."""
    seed, step = STEPS[name]
    if step.compatible or excuse(step):
        return False
    toolchain = Toolchain("gcc", 13, *DRIVERS["gcc"])
    config = default_config(seed.lang, toolchain).with_(evidence="binary")
    kinds = {kind for group in step.kinds for kind in group.split()}
    return any(kind_observable(kind, config) for kind in kinds)


@LINUX_ONLY
@pytest.mark.parametrize(
    "name", tuple(n for n in STEPS if _symbols_can_show(n) or matching(SYMBOLS_KEPT, n))
)
def test_the_symbol_table_keeps_quiet_where_the_table_says_so(name, tmp_path) -> None:
    seed, step = STEPS[name]
    driver = DRIVERS["gcc"][seed.lang == "c++"]
    if shutil.which(driver) is None or shutil.which("nm") is None:
        pytest.skip("needs GCC and binutils")
    if not common_oracle.applicable(step):
        pytest.skip(f"{name} needs {step.host_arch}")
    seen = recorded_difference(seed, step, driver, tmp_path, symbols_only=True)
    assert (not seen) == bool(matching(SYMBOLS_KEPT, name)), seen


@LINUX_ONLY
@pytest.mark.parametrize("family", tuple(DRIVERS))
@pytest.mark.parametrize("name", tuple(n for n in STEPS if _symbols_can_show(n)))
def test_only_the_stated_symbols_depend_on_inlining(name, family, tmp_path) -> None:
    if matching(SYMBOLS_KEPT, name):
        pytest.skip("the symbols never change")
    seed, step = STEPS[name]
    driver = DRIVERS[family][seed.lang == "c++"]
    if shutil.which(driver) is None or shutil.which("nm") is None:
        pytest.skip(f"needs {driver} and binutils")
    if not common_oracle.applicable(step):
        pytest.skip(f"{name} needs {step.host_arch}")
    seen = recorded_difference(
        seed, step, driver, tmp_path, symbols_only=True, flags=("-O2",)
    )
    assert (not seen) == bool(matching(INLINE_COPY, name)), seen


@pytest.fixture(scope="module")
def context(tmp_path_factory) -> CellContext:
    return CellContext.at(tmp_path_factory.mktemp("common-lanes"), stored=True)


@pytest.mark.parametrize("lane", tuple(common_lanes.LANES))
@pytest.mark.parametrize("name", tuple(OPERATORS))
def test_each_lane_answers(name, lane, context, monkeypatch) -> None:
    producer = common_lanes.producer_for(lane)
    if producer is None:
        pytest.skip("no C and C++ compiler is installed")
    monkeypatch.setenv(PUBLIC_DUMP_ENV, "1")
    op = OPERATORS[name]
    seed = common_lanes.seed_of(op)
    config = common_lanes.lane_config(op, seed.lang, lane, producer)
    cell = common_lanes.run_cell(op, seed, config, context)
    if cell.status in ("not-applicable", "unavailable"):
        pytest.skip(cell.reason)
    assert common_lanes.failure(cell) is None
