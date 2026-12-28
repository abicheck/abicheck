# SPDX-License-Identifier: Apache-2.0
"""Edits of a queue-based function: the recorded lanes, and compiled parts."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from abiforge.model.finding import Finding
from abiforge.model.sycl_evolution import SHAPES, Cell, cells, predictions
from abiforge.model.sycl_goal import (
    EVOLUTION_LANES,
    evolution,
    evolution_table,
    evolution_totals,
)
from abiforge.run import sycl_evolution
from tests._integration_platform import LINUX_ONLY

#: Clients (``clients``, ``sdk``) and cells (``castxml``, ``clang``) that agree.
#: Raise a floor when the space grows.
FLOORS = {"clients": 1099, "sdk": 1099, "castxml": 328, "clang": 328}
#: The two shapes with the most and the least that a caller can write.
QUICK = ("free", "c_linkage")
#: Each library pair is one test. A namespace edit has one pair for all shapes.
PAIRS = {name: (name, chosen) for name, chosen in sycl_evolution.shards(SHAPES)}
OTHERS = [name for name in PAIRS if name not in QUICK]


def test_the_model_enumerates_the_generated_space() -> None:
    space = list(cells(SHAPES))
    assert set(predictions().impacts) == {(c.shape, c.edit.name) for c in space}
    assert set(predictions().clients) == {
        (c.shape, c.edit.name, k.form) for c in space for k in c.clients()
    }


def test_every_lane_ran_the_whole_space() -> None:
    rows = evolution()
    assert tuple(rows) == SHAPES
    for shape in SHAPES:
        chosen = list(cells((shape,)))
        sizes = {
            "cells": len(chosen),
            "clients": sum(len(tuple(c.clients())) for c in chosen),
        }
        for lane, unit in EVOLUTION_LANES.items():
            assert rows[shape][lane][unit] == sizes[unit], (shape, lane)


@pytest.mark.parametrize("lane", EVOLUTION_LANES)
def test_coverage_only_grows(lane: str) -> None:
    covered, _ = evolution_totals(lane)
    assert covered >= FLOORS[lane]


def test_the_plan_shows_the_recorded_table() -> None:
    plan = Path(__file__).parents[1] / "docs/contribute/plans/abiforge-sycl-coverage.md"
    assert evolution_table() in plan.read_text(encoding="utf-8")


def _cell(shape: str, impact: str) -> Cell:
    return next(
        c
        for c in cells((shape,))
        if predictions().impacts[shape, c.edit.name] == impact
    )


@pytest.mark.parametrize("shape", SHAPES)
def test_an_expectation_has_a_floor_and_a_ceiling(shape: str) -> None:
    def problem(cell: Cell, impact: str) -> str | None:
        return sycl_evolution.expected_problem(cell, [Finding("K", "x", impact=impact)])

    source = _cell(shape, "API_BREAK")
    assert problem(source, "API_BREAK") is None
    assert (problem(source, "COMPATIBLE_WITH_RISK") or "").startswith("MISSED")
    assert (problem(source, "BREAKING") or "").startswith("EXCESS")
    assert sycl_evolution.expected_problem(source, [])
    harmless = _cell(shape, "COMPATIBLE")
    assert problem(harmless, "COMPATIBLE_WITH_RISK") is None
    assert problem(harmless, "API_BREAK")


def _judge(
    tmp_path: Path, pair: str, compiler: str, backend: str | None = None
) -> None:
    for tool in (compiler, backend):
        if tool and shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    for report in sycl_evolution.judge_shard(
        PAIRS[pair], tmp_path, compiler, backend
    ).values():
        assert not report.refuted
        assert not report.problems
        assert not report.strays


def test_the_pairs_hold_every_cell_once() -> None:
    held = [cell.name for _, chosen in PAIRS.values() for cell in chosen]
    assert sorted(held) == sorted(cell.name for cell in cells(SHAPES))


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("pair", QUICK)
def test_real_clients_meet_what_the_model_predicts(pair: str, tmp_path: Path) -> None:
    _judge(tmp_path, pair, "g++")


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("pair", OTHERS)
def test_real_clients_of_the_other_pairs(pair: str, tmp_path: Path) -> None:
    _judge(tmp_path, pair, "g++")


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("pair", PAIRS)
def test_the_checker_reports_what_the_clients_meet(
    pair: str, backend: str, tmp_path: Path
) -> None:
    _judge(tmp_path, pair, "g++", backend)


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("pair", PAIRS)
def test_clients_of_the_sdk_meet_the_same(pair: str, tmp_path: Path) -> None:
    _judge(tmp_path, pair, "icpx")
