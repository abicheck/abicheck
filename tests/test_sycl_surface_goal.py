# SPDX-License-Identifier: Apache-2.0
"""The SYCL surface goal: the recorded coverage, and a compiled part of it."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from abiforge.model.finding import Finding
from abiforge.model.sycl_goal import LANES, coverage, shares, table, totals
from abiforge.model.sycl_predictions import predictions
from abiforge.model.sycl_space import FAMILIES, cells
from abiforge.run import sycl_host_slots, sycl_surface_census
from tests._integration_platform import LINUX_ONLY

SPACE = {cell.name: cell for cell in cells()}
#: Covered cells of each lane. Raise a floor when a run records more.
FLOORS = {"sdk": 40990, "castxml": 40990, "clang": 40990}


def test_every_lane_ran_the_whole_space() -> None:
    model = predictions()
    rows = coverage()
    assert list(rows) == list(FAMILIES)
    for family, lanes in rows.items():
        for lane in LANES:
            row = lanes[lane]
            assert row["cells"] == model.cells[family], (family, lane)
            assert row["agree"] + len(row["known"]) == row["cells"], (family, lane)


@pytest.mark.parametrize("lane", LANES)
def test_coverage_only_grows(lane: str) -> None:
    covered, weighted = totals(coverage(), lane)
    assert covered >= FLOORS[lane]
    assert weighted >= 0.99


def test_no_cell_is_a_recorded_exception() -> None:
    for family, lanes in coverage().items():
        for lane in LANES:
            assert not lanes[lane]["known"], (family, lane)


def test_the_census_covers_every_published_sycl_parameter() -> None:
    assert shares()["other"] == 0
    assert sum(shares().values()) == pytest.approx(1, abs=1e-3)


def test_every_counted_name_has_a_state() -> None:
    """A family that counts a type it has no state for would claim to cover it."""
    for name, family in sycl_surface_census._FAMILY.items():
        states = " ".join(FAMILIES[family])
        # A type that the headers rename, or that is an argument of the state.
        spelled = {"mode": "access_mode", "half_impl": "half"}.get(name, name)
        assert re.search(rf"\b{spelled}\b", states), name


@pytest.mark.parametrize(
    ("signature", "own", "families"),
    [
        (
            "sycl::_V1::event lib::gemm<float>(sycl::_V1::queue&, sycl::_V1::span<float>)",
            "lib::gemm<float>",
            ["runtime", "span"],
        ),
        (
            "void lib::copy<float, sycl::_V1::sampler>(sycl::_V1::sampler)",
            "lib::copy<float, sycl::_V1::sampler>",
            ["image"],
        ),
        (
            "lib::wait(std::vector<sycl::_V1::event> const&)",
            "lib::wait",
            ["dependencies"],
        ),
        ("lib::set(sycl::_V1::info::other_enum)", "lib::set", ["other"]),
        ("lib::axpy(int, float const*)", "lib::axpy", [None, "usm"]),
    ],
)
def test_the_census_reads_a_template_instances_own_name(
    signature: str, own: str, families: list[str | None]
) -> None:
    parsed = sycl_surface_census.parameters(signature)
    assert parsed is not None
    assert parsed[0] == own
    assert [sycl_surface_census.family(p) for p in parsed[1]] == families


@pytest.mark.parametrize("family", ["dependencies", "usm"])
def test_an_expectation_needs_its_own_finding(family: str) -> None:
    """Another finding's severity does not make a misgraded one right."""
    cell = next(c for c in cells((family,)) if c.position == "parameter")
    expected = sycl_host_slots.expected(cell)
    right = Finding("FUNC_REMOVED", "x", impact="BREAKING")
    other = Finding("SOMETHING_ELSE", "x", impact="BREAKING")
    misgraded = Finding("FUNC_REMOVED", "x", impact="COMPATIBLE")
    assert expected.problem([right]) is None
    assert expected.problem([other])
    assert expected.problem([misgraded, other])
    assert expected.problem([])


@pytest.mark.parametrize(
    ("family", "position", "old", "new", "impact"),
    [
        # Equal sizes; the result moves between a hidden pointer and registers.
        ("dependencies", "result", 1, 2, "BREAKING"),
        ("runtime", "result", 1, 12, "BREAKING"),
        ("dependencies", "field", 1, 2, "API_BREAK"),
        # Equal sizes; the derived class loses the base's tail padding.
        ("device_data", "base", 2, 3, "BREAKING"),
        ("device_data", "field", 2, 3, "API_BREAK"),
        # The old name is gone: std::string adds an ABI tag to it.
        ("error", "pointer_result", 1, 5, "BREAKING"),
        ("error", "pointer_field", 1, 5, "API_BREAK"),
        # A const reference takes the converted pointer, a pointer to it does not.
        ("usm", "reference_result", 1, 0, "COMPATIBLE_WITH_RISK"),
        ("usm", "pointer_result", 1, 0, "API_BREAK"),
    ],
)
def test_a_break_that_the_size_does_not_show(
    family: str, position: str, old: int, new: int, impact: str
) -> None:
    (cell,) = (
        c for c in cells((family,)) if c.position == position and c.states == (old, new)
    )
    assert predictions().impact(cell) == impact


def test_the_plan_shows_the_recorded_table() -> None:
    plan = Path(__file__).parents[1] / "docs/contribute/plans/abiforge-sycl-coverage.md"
    assert table() in plan.read_text(encoding="utf-8")


#: Each library pair is one test, because a whole family can take ten minutes.
#: A pull request builds a third of them, and the weekly run builds all.
SHARDS = [f"{family}.{part}" for family, part in sycl_host_slots.shards(FAMILIES)]
_FAST = {"usm.0", "dependencies.0", "buffer.0", "element.0", "command_group.0"}


def _shard(name: str) -> tuple[str, int]:
    family, _, part = name.partition(".")
    return family, int(part)


def _judge(tmp_path: Path, shard: str, backend: str) -> None:
    for tool in ("g++", backend):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    report = sycl_host_slots.judge_shard(_shard(shard), tmp_path, "g++", backend)
    assert not report.refuted
    assert not report.problems
    assert not report.strays


def test_the_shards_hold_every_cell_once() -> None:
    held = [c for name in SHARDS for c in sycl_host_slots.shard_cells(_shard(name))]
    assert held == list(SPACE.values())


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("shard", sorted(_FAST))
def test_the_checker_reports_what_the_model_predicts(
    shard: str, backend: str, tmp_path: Path
) -> None:
    _judge(tmp_path, shard, backend)


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.sparse_matrix(sample=3)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("shard", sorted(set(SHARDS) - _FAST))
def test_the_checker_agrees_on_the_other_families(
    shard: str, backend: str, tmp_path: Path
) -> None:
    _judge(tmp_path, shard, backend)


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("shard", SHARDS)
def test_the_declarations_match_the_sdk(shard: str, tmp_path: Path) -> None:
    if shutil.which("icpx") is None:
        pytest.skip("icpx is not installed")
    report = sycl_host_slots.compare_declarations(_shard(shard), tmp_path, "icpx")
    assert not report.refuted
    assert not report.problems
