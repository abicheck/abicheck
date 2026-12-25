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

SPACE = {cell.name: cell for cell in cells()}
#: Covered cells of each lane. Raise a floor when a run records more.
FLOORS = {"sdk": 13396, "castxml": 13356, "clang": 13298}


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


def test_a_known_cell_is_one_type_respelled() -> None:
    """No recorded exception hides a missed break: each is a false positive."""
    for lanes in coverage().values():
        for lane in LANES:
            for name in lanes[lane]["known"]:
                assert predictions().same_type(SPACE[name]), name
                assert sycl_host_slots.is_known(SPACE[name]), name


def test_the_most_used_families_are_covered_in_full() -> None:
    use = shares()
    for family in sorted(FAMILIES, key=use.__getitem__, reverse=True)[:4]:
        for lane in LANES:
            assert not coverage()[family][lane]["known"], (family, lane)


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


def _judge(tmp_path: Path, family: str, backend: str) -> None:
    for shard in sycl_host_slots.shards([family]):
        report = sycl_host_slots.judge_shard(shard, tmp_path, "g++", backend)
        assert not report.refuted
        assert not report.problems
        assert not report.strays
        assert set(report.known) <= set(coverage()[family][backend]["known"])


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("family", ["usm", "dependencies", "buffer", "element"])
def test_the_checker_reports_what_the_model_predicts(
    family: str, backend: str, tmp_path: Path
) -> None:
    for tool in ("g++", backend):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    _judge(tmp_path, family, backend)


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    "family", sorted(set(FAMILIES) - {"usm", "dependencies", "buffer", "element"})
)
def test_the_checker_agrees_on_the_other_families(
    family: str, backend: str, tmp_path: Path
) -> None:
    for tool in ("g++", backend):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    _judge(tmp_path, family, backend)


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("family", FAMILIES)
def test_the_declarations_match_the_sdk(family: str, tmp_path: Path) -> None:
    if shutil.which("icpx") is None:
        pytest.skip("icpx is not installed")
    for shard in sycl_host_slots.shards([family]):
        report = sycl_host_slots.compare_declarations(shard, tmp_path, "icpx")
        assert not report.refuted
        assert not report.problems
