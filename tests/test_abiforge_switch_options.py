# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""The thirteen builds for popular Linux switches, and the proof's table."""

from __future__ import annotations

import itertools
import platform
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.finding import Finding
from abiforge.model.switch_options import (
    CHAIN,
    GATES,
    IMPACT,
    KINDS,
    LEFT_OUT,
    OPTIONS,
    ROWS,
    Option,
    row,
    shows,
)
from abiforge.model.switch_pairs import APART, BUILDS, pair_build
from abiforge.run import switch_options as runner

FIXTURE = Path(__file__).parents[1] / "formal/fixtures/switch_options.csv"
BY_TEXT = {o.text: o for o in OPTIONS}


def test_the_table_is_the_one_lean_proves_things_about():
    assert runner.fixture() == FIXTURE.read_text(encoding="utf-8")


def test_the_pairs_are_the_ones_lean_proves_things_about():
    fixture = FIXTURE.with_name("switch_pairs.csv")
    assert runner.pair_fixture() == fixture.read_text(encoding="utf-8")


def test_the_table_is_well_formed():
    assert len(BY_TEXT) == len(OPTIONS) and not BY_TEXT.keys() & LEFT_OUT.keys()
    assert {o.row for o in OPTIONS} == set(range(ROWS))
    for option in OPTIONS:
        assert set(option.gates) <= GATES.keys()
        assert not option.note or option.note in KINDS
        assert not option.needs or BY_TEXT[option.needs].row == option.row
    assert {gate for o in OPTIONS for gate in o.gates} == GATES.keys()


@pytest.mark.parametrize("compiler", ["gcc", "clang", "intel"])
def test_every_option_is_shown_by_its_build(compiler):
    for index in range(ROWS):
        build = row(index, compiler)
        assert [o.text for o in build if not shows(build, o)] == []


def test_no_build_shows_two_options_of_the_chain():
    assert len(CHAIN) == ROWS
    for first, second in itertools.combinations(CHAIN, 2):
        pair = (BY_TEXT[first], BY_TEXT[second])
        assert not all(shows(pair, option) for option in pair)


@pytest.mark.parametrize("compiler", ["gcc", "clang", "intel"])
def test_every_two_options_are_shown_together(compiler):
    together = set()
    known: dict[str, Option] = {}
    for index in range(len(BUILDS)):
        build = pair_build(index, compiler)
        known |= {o.text: o for o in build}
        assert [o.text for o in build if not shows(build, o)] == []
        assert all(not o.needs or BY_TEXT[o.needs] in build for o in build)
        together |= set(itertools.combinations([o.text for o in build], 2))
    assert known.keys() == {o.text for o in OPTIONS if compiler in o.known}
    for first, second in itertools.combinations(known.values(), 2):
        pair = (first, second)
        apart = not all(shows(pair, option) for option in pair)
        assert (
            apart or {(first.text, second.text), (second.text, first.text)} & together
        )


def test_no_build_has_two_of_the_pairs_apart():
    assert len(APART) == len(BUILDS)
    for one, other in itertools.combinations(APART, 2):
        both = [OPTIONS[i] for i in {*one, *other}]
        assert not all(shows(both, option) for option in both)


#: What the released build has where a setting always has a value.
RELEASED = {
    "optimization": "-O2",
    "std:CXX": "c++17",
    "exceptions:CXX": "on",
    "rtti:CXX": "on",
    "sanitizer": "none",
    "lto": "off",
}


def _findings(index: int) -> list[Finding]:
    found = []
    for option in row(index):
        if option.note:
            key, value = option.named
            kind = KINDS[option.note]
            symbol = f"build-option:{key}"
            sides = {"old_value": RELEASED.get(key), "new_value": value}
            found.append(Finding(kind, symbol, impact=IMPACT[kind], **sides))
    return found


def _result(found: list[Finding]) -> Judgement:
    kinds = frozenset(f.kind for f in found)
    return Judgement("BREAKING", kinds, frozenset(), tuple(found))


@pytest.mark.parametrize("index", range(ROWS))
def test_each_option_needs_its_own_finding(index):
    options, found = row(index), _findings(index)
    assert runner.option_problems(options, _result(found)) == []
    for position in range(len(found)):
        rest = found[:position] + found[position + 1 :]
        (problem,) = runner.option_problems(options, _result(rest))
        assert "no finding names it" in problem
        (problem,) = runner.option_problems(options, _result([*found, found[position]]))
        assert "2 findings name it" in problem
        wrong = replace(found[position], old_value="wrong")
        problems = runner.option_problems(options, _result([*rest, wrong]))
        assert any("no finding names it" in p for p in problems)
    stray = Finding("X", "build-option:-fstray", impact="COMPATIBLE", new_value="on")
    (problem,) = runner.option_problems(options, _result([*found, stray]))
    assert "-fstray" in problem


def test_the_measured_size_must_be_reported():
    none, both = frozenset(), frozenset({"avx", "fma"})
    size = Finding(
        "TYPE_SIZE_CHANGED", "Packet", impact="BREAKING", old_value="16", new_value="32"
    )
    assert runner.layout_problems(none, both, _result([size])) == []
    assert len(runner.layout_problems(both, both, _result([]))) == 1  # BREAKING
    same = replace(_result([]), verdict="COMPATIBLE")
    assert runner.layout_problems(both, both, same) == []
    assert len(runner.layout_problems(both, both, replace(same, findings=(size,)))) == 1
    swapped = replace(size, old_value="32", new_value="16")
    for wrong in ([], [swapped], [size, size]):
        assert len(runner.layout_problems(none, both, _result(wrong))) == 1


#: The campaign builds and runs x86-64 libraries.
native = pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64"),
    reason="needs Linux x86-64",
)


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("cc", ["g++", "clang++", "icpx"])
@native
def test_the_checker_reads_every_option(tmp_path, cc):
    if shutil.which(cc) is None or shutil.which("clang++") is None:
        pytest.skip(f"needs {cc} and clang++")
    report = runner.audit(tmp_path, cc, backend="clang", jobs=2)
    found = [a["problems"] for r in report["rows"] for a in r["answers"].values()]
    assert [p for problems in found for p in problems] == []


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("part", range(6))
@pytest.mark.parametrize("cc", ["g++", "clang++", "icpx"])
@native
def test_the_checker_reads_every_two_options(tmp_path, cc, part):
    if shutil.which(cc) is None or shutil.which("clang++") is None:
        pytest.skip(f"needs {cc} and clang++")
    chosen = slice(part, None, 6)
    report = runner.audit(
        tmp_path, cc, backend="clang", jobs=2, pairs=True, part=chosen
    )
    found = [a["problems"] for r in report["rows"] for a in r["answers"].values()]
    assert [p for problems in found for p in problems] == []


@pytest.mark.integration
@pytest.mark.skipif(
    not (shutil.which("g++") and shutil.which("clang++")), reason="needs g++, clang++"
)
@native
def test_a_lost_macro_is_noticed(tmp_path, monkeypatch):
    """The run is a test of the checker only if a broken one fails it."""
    from abicheck.buildsource import per_file_options

    driver = shutil.which("g++")
    released = tmp_path / "released"
    runner._build(released, driver, ())
    control = runner.measure(tmp_path, driver, "gcc", "clang", False, 4)
    assert "size" in control["fields"]
    for direction in ("forward", "reversed"):
        assert control["answers"][direction]["problems"] == []

    # Replay the same binaries and compile commands, losing exactly one
    # inferred macro. A stub with an obsolete signature can instead throw
    # during option recovery and silently lose the whole command line.
    infer = per_file_options.option_macros

    def lose_size(*args, **kwargs):
        macros = infer(*args, **kwargs)
        macros.pop("__OPTIMIZE_SIZE__", None)
        return macros

    monkeypatch.setattr(per_file_options, "option_macros", lose_size)
    answers = runner.ask(
        released,
        tmp_path / "row-4",
        driver,
        row(4, "gcc"),
        frozenset(control["fields"]),
        "clang",
    )
    for direction in ("forward", "reversed"):
        problems = answers[direction]["problems"]
        assert [p for p in problems if p.startswith("header parse")] == [
            "header parse misses ['size']"
        ]
