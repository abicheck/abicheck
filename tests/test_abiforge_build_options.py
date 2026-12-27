# SPDX-License-Identifier: Apache-2.0
"""Bind the twelve option builds to the exported proof and check the judge."""

from __future__ import annotations

import csv
import os
import platform
import shutil
from collections import Counter
from dataclasses import astuple
from pathlib import Path

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.build_options import (
    BASELINE,
    EXPECTED,
    FAMILIES,
    IMPACT,
    LEVELS,
    Build,
    breaks,
    domain,
    header_domain,
    isa_level,
    notes,
    openmp_on,
    schedule,
)
from abiforge.model.finding import Finding
from abiforge.run import build_options as runner, build_options_fixture as fixture

_FIXTURES = Path(__file__).parents[1] / "formal/fixtures"
_MEASURED = ("level", "omp_on", "size", "align", "wide_at", "lock_at", "tail_at")


def _table(name: str) -> list[dict[str, str]]:
    with (_FIXTURES / name).open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _measured(build: Build) -> dict[str, str]:
    numbers = (LEVELS[build.level], int(build.omp_on), *astuple(build.layout))
    return dict(zip(_MEASURED, map(str, numbers), strict=True))


def test_schedule_matches_the_exported_proof() -> None:
    expected = [
        {"index": str(i), **build.values, **_measured(build)}
        for i, build in enumerate(schedule())
    ]
    assert _table("build_options.csv") == expected


def test_every_header_state_matches_the_exported_proof() -> None:
    expected = [
        {
            **{f: build.values[f] for f in ("isa", "feature", "openmp")},
            **_measured(build),
        }
        for build in header_domain()
    ]
    assert len(expected) == 120
    assert _table("build_option_layouts.csv") == expected


def test_twelve_builds_hold_every_value_and_every_layout() -> None:
    plan = schedule()
    assert len(plan) == len(set(plan)) == 12
    for family, values in FAMILIES.items():
        assert {b.values[family] for b in plan} == set(values), family
    layouts = {b.layout for b in header_domain()}
    assert {b.layout for b in plan} == layouts
    assert len(layouts) == len({b.key for b in header_domain()}) == 12


def test_no_smaller_set_is_enough() -> None:
    """A build carries one value per family and one layout.

    So a set of builds needs at least as many members as the largest family,
    and at least as many as there are layouts. The schedule meets the larger
    of these bounds, not their sum or their product.
    """
    sizes = [len(values) for values in FAMILIES.values()]
    assert sizes == [12, 2, 5, 9, 9]
    builds = list(domain())
    assert len(builds) == len(set(builds)) == 9720
    layouts = {b.layout for b in builds}
    assert len(schedule()) == max(*sizes, len(layouts))
    # Each row is the only one with its isa value and with its layout.
    assert set(Counter(b.isa for b in schedule()).values()) == {1}
    assert set(Counter(b.layout for b in schedule()).values()) == {1}


@pytest.mark.parametrize(
    ("line", "level"),
    [
        ("", 0),
        ("-axCORE-AVX512", 0),
        ("-march=haswell -axCORE-AVX512", 1),
        ("-xCORE-AVX512 -march=x86-64", 0),
        ("-march=x86-64 -xCORE-AVX512", 2),
        ("-mno-avx512f -xCORE-AVX512", 1),
        ("-mavx512f -march=x86-64", 2),
        ("-mno-avx512f -mavx512f", 2),
    ],
)
def test_the_last_processor_wins_and_feature_switches_adjust_it(
    line: str, level: int
) -> None:
    assert isa_level(tuple(line.split())) == level


@pytest.mark.parametrize(
    ("line", "on"),
    [
        ("", False),
        ("-qopenmp", True),
        ("-qopenmp -qno-openmp", False),
        ("-qno-openmp -qopenmp", True),
        ("-qopenmp -fno-openmp", True),
        ("-fopenmp -qno-openmp", True),
        ("-fopenmp -fno-openmp", False),
        ("-qopenmp -fopenmp -qno-openmp -fno-openmp", False),
    ],
)
def test_the_two_openmp_switches_are_separate(line: str, on: bool) -> None:
    assert openmp_on(tuple(line.split())) is on


def test_every_changed_value_has_a_stated_meaning() -> None:
    for family, values in FAMILIES.items():
        assert list(EXPECTED[family]) == list(values)[1:]
    assert notes(BASELINE) == {}
    # A macro shows in the declarations it changes. The other one ends released.
    silent = {
        (family, value)
        for family, row in EXPECTED.items()
        for value, note in row.items()
        if note is None
    }
    assert silent == {("feature", "on"), ("openmp", "q_cancelled")}
    assert Build(openmp="q_cancelled").key == BASELINE.key


def _result(verdict: str, *findings: Finding) -> Judgement:
    return Judgement(
        verdict, frozenset(f.kind for f in findings), frozenset(), findings
    )


def _notes(build: Build) -> list[Finding]:
    return [
        Finding(
            note.kind,
            note.symbol + "x",
            impact=IMPACT[note.kind],
            new_value=note.marks[0],
        )
        for note in notes(build).values()
    ]


@pytest.mark.parametrize("build", schedule(), ids=lambda b: b.isa)
def test_each_option_family_needs_its_own_finding(build: Build) -> None:
    complete = _notes(build)
    assert runner.option_problems(build, _result("BREAKING", *complete)) == []
    for index in range(len(complete)):
        partial = complete[:index] + complete[index + 1 :]
        (problem,) = runner.option_problems(build, _result("BREAKING", *partial))
        assert "no " in problem and "finding names it" in problem
        wrong = [*partial, _swap_kind(complete[index])]
        (problem,) = runner.option_problems(build, _result("BREAKING", *wrong))
        assert "expected " in problem


def _swap_kind(finding: Finding) -> Finding:
    (other,) = set(IMPACT) - {finding.kind}
    return Finding(
        other, finding.symbol, impact=IMPACT[other], new_value=finding.new_value
    )


@pytest.mark.parametrize(
    ("build", "symbol", "value"),
    [
        (Build("x512_then_base"), "build-option:-march", "-march=skylake-avx512"),
        (Build(feature="on"), "build-option:-DWIDE_ID", "on"),
        # An option of another build, beside the right one or alone.
        (Build(link="now"), "build-option:-march", "-march=haswell"),
        (Build(link="symbolic"), "link-option:-Bsymbolic", "functions"),
        (Build(codegen="tune"), "build-option:-funroll-loops", "on"),
        (BASELINE, "link-option:-static-libgcc", "on"),
        (Build("march512_then_x2"), "build-option:-march", "-march=skylake-avx512"),
        (Build("march2_then_x512"), "build-option:-march", "-march=haswell"),
        (Build(openmp="q_cancelled"), "build-option:-qopenmp", "on"),
        (Build(openmp="q_then_fno"), "build-option:-fopenmp", "off"),
    ],
)
def test_a_setting_that_is_not_in_effect_must_not_be_reported(
    build: Build, symbol: str, value: str
) -> None:
    note = Finding("BUILD_CONTEXT_CHANGED", symbol, impact="COMPATIBLE")
    stale = Finding(note.kind, symbol, impact=note.impact, new_value=value)
    result = _result("COMPATIBLE", *_notes(build), stale)
    (problem,) = runner.option_problems(build, result)
    assert "not in effect" in problem


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("family", ["codegen", "link"])
def test_a_note_with_the_wrong_value_does_not_count(family: str, reverse: bool) -> None:
    for value in list(FAMILIES[family])[1:]:
        build = Build(**{family: value})
        ((_, note),) = notes(build).items()
        name = note.marks[0].partition(" ")[0]
        wrong = Finding(
            note.kind,
            f"{note.symbol}{name}",
            impact=IMPACT[note.kind],
            old_value="wrong" if reverse else None,
            new_value=None if reverse else "wrong",
        )
        problems = runner.option_problems(
            build, _result("COMPATIBLE", wrong), reverse=reverse
        )
        assert any("finding names it" in p for p in problems), value


@pytest.mark.parametrize("family", ["isa", "openmp", "codegen", "link"])
def test_a_value_that_only_contains_the_right_one_does_not_count(family: str) -> None:
    for value in list(FAMILIES[family])[1:]:
        build = Build(**{family: value})
        for finding in _notes(build):
            for suffix in ("0", "-v3"):
                near = Finding(
                    finding.kind,
                    finding.symbol,
                    impact=finding.impact,
                    new_value=f"{finding.new_value}{suffix}",
                )
                result = _result("COMPATIBLE", near)
                problems = runner.option_problems(build, result)
                assert any("finding names it" in p for p in problems), value


def test_a_checker_that_always_says_the_same_fails_every_row() -> None:
    """Such a checker names every option of three families, used or not."""
    always = [
        finding
        for family in ("codegen", "link")
        for value in list(FAMILIES[family])[1:]
        for finding in _notes(Build(**{family: value}))
    ]
    for build in (BASELINE, *schedule()):
        result = _result("COMPATIBLE", *{*_notes(build), *always})
        assert runner.option_problems(build, result), build.name


def test_a_note_with_its_sides_swapped_is_wrong() -> None:
    build = Build(link="symbolic")
    forward = _result("COMPATIBLE_WITH_RISK", *_notes(build))
    assert runner.option_problems(build, forward) == []
    assert len(runner.option_problems(build, forward, reverse=True)) == 2


def test_a_tuning_note_does_not_pay_for_a_processor_note() -> None:
    build = Build("x_avx2", codegen="tune")
    tune = Finding(
        "BUILD_CONTEXT_CHANGED",
        "build-option:-mtune",
        impact="COMPATIBLE",
        new_value="-mtune=haswell",
    )
    (problem,) = runner.option_problems(build, _result("BREAKING", tune))
    assert problem.startswith("isa=x_avx2: no ")


def _packet(kind: str, old: int, new: int) -> Finding:
    return Finding(
        kind, "Packet", impact="BREAKING", old_value=str(old), new_value=str(new)
    )


def test_the_layout_answer_must_carry_the_measured_numbers() -> None:
    new = Build("x_512")
    size = _packet("TYPE_SIZE_CHANGED", 192, 1024)
    align = _packet("TYPE_ALIGNMENT_CHANGED", 64, 512)
    good = _result("BREAKING", size, align)
    assert runner.layout_problems(BASELINE, new, good) == []
    # A break against the wrong processor is not the right answer.
    short = _result("BREAKING", _packet("TYPE_SIZE_CHANGED", 192, 512), align)
    assert "saw ['192 -> 512']" in runner.layout_problems(BASELINE, new, short)[0]
    assert len(runner.layout_problems(BASELINE, new, _result("NO_CHANGE"))) == 3
    assert len(runner.layout_problems(new, BASELINE, good)) == 2


def test_an_unchanged_layout_must_not_be_a_break() -> None:
    for build in (b for b in header_domain() if not breaks(b)):
        assert build.layout == BASELINE.layout
        clean = _result("COMPATIBLE_WITH_RISK", *_notes(build))
        assert runner.layout_problems(BASELINE, build, clean) == []
        for bad in (
            _result("BREAKING"),
            _result("COMPATIBLE", _packet("TYPE_SIZE_CHANGED", 1, 2)),
        ):
            assert runner.layout_problems(BASELINE, build, bad)


def test_the_option_replay_sees_families_that_affect_each_other() -> None:
    first, second = Build("x_512"), Build(link="now")
    both = Build("x_512", link="now")
    a, b = ("A", "build-option:a"), ("B", "link-option:b")
    singles = [
        (BASELINE, frozenset(), []),
        (first, frozenset({a}), []),
        (second, frozenset({b}), ["wrong"]),
    ]
    clean = runner.summarize_replay([*singles, (both, frozenset({a, b}), [])])
    assert clean["rows_where_families_interact"] == 0
    assert (clean["rows_with_problems"], clean["problems"]) == (1, {"wrong": 1})
    mixed = runner.summarize_replay([*singles, (both, frozenset({a}), [])])
    assert mixed["first_interactions"] == [both.name]


def _receipt(problems: list[str]) -> dict[str, object]:
    return {
        "rows": [
            {
                "options": build.values,
                "layout_changed": breaks(build),
                "witness": {"layout": list(astuple(build.layout))},
                "answers": {
                    "build-data/forward": {
                        "verdict": "BREAKING" if breaks(build) else "COMPATIBLE",
                        "problems": problems,
                    }
                },
            }
            for build in schedule()
        ]
    }


def test_the_summary_is_computed_from_the_rows() -> None:
    summary = runner.summarize(_receipt([]))
    assert (summary["builds"], summary["layouts"]) == (12, 12)
    assert summary["answers"] == {"build-data/forward": {"clean": 1, "break found": 11}}
    assert not runner.failed(summary)
    assert summary["replay_rows_with_problems"] is None
    assert runner.failed(runner.summarize(_receipt(["missing"])))
    short = _receipt([])
    assert isinstance(short["rows"], list)
    short["rows"].pop()
    with pytest.raises(ValueError, match="scheduled rows"):
        runner.summarize(short)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(t) for t in ("icpx", "clang", "nm", "readelf"))
    or not os.access("/proc/cpuinfo", os.R_OK)
    or "avx512f" not in Path("/proc/cpuinfo").read_text(encoding="utf-8").split(),
    reason="Linux x86-64 with AVX-512, the Intel compiler, Clang and GNU binutils",
)
def test_real_builds_have_the_predicted_layouts(tmp_path: Path) -> None:
    driver = shutil.which("icpx")
    assert driver is not None
    tools = fixture.prepare(tmp_path, driver)
    fixture.build_library(tmp_path / "released", tools, BASELINE)
    plan = schedule()
    # The checks of the layout, the exports and the link are in build_library.
    for build in (plan[5], plan[11]):
        fixture.build_library(tmp_path / build.name, tools, build)
        probed = fixture.probe_layout(tmp_path / f"p-{build.name}", driver, build)
        assert probed == build.layout
    row = runner.measure(tmp_path, tools, plan[0])
    assert not row["layout_changed"]
    for way in ("forward", "reversed"):
        assert row["answers"][f"headers/{way}"]["problems"] == []


@pytest.mark.parametrize("family", ["codegen", "link"])
def test_a_second_value_beside_the_right_one_does_not_count(family: str) -> None:
    for value in list(FAMILIES[family])[1:]:
        build = Build(**{family: value})
        for finding in _notes(build):
            both = Finding(
                finding.kind,
                finding.symbol,
                impact=finding.impact,
                new_value=f"{finding.new_value}, other",
            )
            problems = runner.option_problems(build, _result("COMPATIBLE", both))
            assert any("finding names it" in p for p in problems), value
