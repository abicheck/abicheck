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
import shutil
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
    row,
    shows,
)
from abiforge.run import switch_options as runner

FIXTURE = Path(__file__).parents[1] / "formal/fixtures/switch_options.csv"
BY_TEXT = {o.text: o for o in OPTIONS}


def test_the_table_is_the_one_lean_proves_things_about():
    assert runner.fixture() == FIXTURE.read_text(encoding="utf-8")


def test_the_table_is_well_formed():
    assert len(BY_TEXT) == len(OPTIONS) and not BY_TEXT.keys() & LEFT_OUT.keys()
    assert {o.row for o in OPTIONS} == set(range(ROWS))
    for option in OPTIONS:
        assert set(option.gates) <= GATES.keys()
        assert not option.note or option.note in KINDS
        assert not option.needs or BY_TEXT[option.needs].row == option.row
    assert {gate for o in OPTIONS for gate in o.gates} == GATES.keys()


@pytest.mark.parametrize("llvm", [True, False])
def test_every_option_is_shown_by_its_build(llvm):
    for index in range(ROWS):
        build = row(index, llvm=llvm)
        assert [o.text for o in build if not shows(build, o)] == []


def test_no_build_shows_two_options_of_the_chain():
    assert len(CHAIN) == ROWS
    for first, second in itertools.combinations(CHAIN, 2):
        pair = (BY_TEXT[first], BY_TEXT[second])
        assert not all(shows(pair, option) for option in pair)


def _findings(index: int) -> list[Finding]:
    found = []
    for option in row(index):
        if option.note:
            key, value = option.named
            kind = KINDS[option.note]
            symbol = f"build-option:{key}"
            found.append(Finding(kind, symbol, impact=IMPACT[kind], new_value=value))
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
    stray = Finding("X", "build-option:-fstray", impact="COMPATIBLE", new_value="on")
    (problem,) = runner.option_problems(options, _result([*found, stray]))
    assert "-fstray" in problem


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("cc", ["g++", "icpx"])
def test_the_checker_reads_every_option(tmp_path, cc):
    if shutil.which(cc) is None or shutil.which("clang++") is None:
        pytest.skip(f"needs {cc} and clang++")
    report = runner.audit(tmp_path, cc, backend="clang", jobs=2)
    found = [a["problems"] for r in report["rows"] for a in r["answers"].values()]
    assert [p for problems in found for p in problems] == []


@pytest.mark.integration
@pytest.mark.skipif(
    not (shutil.which("g++") and shutil.which("clang++")), reason="needs g++, clang++"
)
def test_a_lost_macro_is_noticed(tmp_path, monkeypatch):
    """The run is a test of the checker only if a broken one fails it."""
    from abicheck.buildsource import per_file_options

    monkeypatch.setattr(per_file_options, "option_macros", lambda argv, cxx: {})
    driver = shutil.which("g++")
    runner._build(tmp_path / "released", driver, ())
    answers = runner.measure(tmp_path, driver, True, "clang", 4)["answers"]
    assert "header parse misses ['size']" in answers["forward"]["problems"]
