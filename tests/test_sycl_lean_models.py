# SPDX-License-Identifier: Apache-2.0
"""The checker and the generator against the Lean SYCL models' exports."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import pytest

from abicheck.compare.sycl_kernels import compare_sycl_kernel_launch
from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.model.sycl_predictions import predictions
from abiforge.model.sycl_space import (
    FAMILIES,
    POSITIONS,
    TRANSPORTS,
    cells,
    copyable,
    is_class,
)

LAUNCH = Path(__file__).resolve().parents[1] / "formal/fixtures/sycl_launch.csv"
_ASPECTS = {"fp16": 5, "fp64": 6}


def test_the_model_enumerates_the_generated_space() -> None:
    model = predictions()
    assert model.cells == dict(Counter(cell.family for cell in cells()))
    assert sum(model.cells.values()) == 40990
    assert set(model.transports) == set(TRANSPORTS)
    assert {key[0] for key in model.impacts} == {p.name for p in POSITIONS}
    for family, states in FAMILIES.items():
        for index, state in enumerate(states):
            row = model.states[family, index]
            assert (row.copyable, row.is_class) == (copyable(state), is_class(state))


def _row(aspects: str, group: str, sub_group: str, *, ranked: bool) -> dict:
    row: dict = {
        "aspects": [_ASPECTS[a] for a in aspects.split("+") if a],
    }
    if group:
        sizes = [int(size) for size in group.split("x")]
        row["reqd_work_group_size"] = sizes
        if ranked:
            row["work_group_num_dim"] = [len(sizes)]
    if sub_group:
        row["reqd_sub_group_size"] = [int(sub_group)]
    return row


@pytest.fixture(scope="module")
def launches() -> list[tuple[list[str], str]]:
    with LAUNCH.open(newline="", encoding="utf-8") as handle:
        return [(state.split("/"), answers) for state, answers in csv.reader(handle)]


def _kinds(digit: str) -> set[ChangeKind]:
    """The findings of one answer of the model, a bit for each."""
    bits = (
        ChangeKind.SYCL_KERNEL_ASPECT_REQUIRED,
        ChangeKind.SYCL_KERNEL_LAUNCH_SIZE_REQUIRED,
    )
    return {kind for bit, kind in enumerate(bits) if int(digit) >> bit & 1}


@pytest.mark.parametrize("target", [None, "spir64"])
def test_launch_requirements_match_the_proved_rule(launches, target) -> None:
    """Every ordered pair of 60 requirement states (3,600 comparisons)."""
    states = [_row(*state, ranked=True) for state, _ in launches]
    if target:
        for row in states:
            row["kernel_arguments"] = {"target": target}
    wrong = []
    for (old, answers), before in zip(launches, states, strict=True):
        for (new, _), after, digit in zip(launches, states, answers, strict=True):
            kinds = {
                change.kind
                for change in compare_sycl_kernel_launch("_ZTS1K", [before], [after])
            }
            want = _kinds(digit)
            if kinds != want:
                wrong.append((old, new, kinds, want))
    assert not wrong, wrong[:5]


def test_an_unrecorded_rank_hides_only_a_rank_change(launches) -> None:
    """Snapshots from before the rank was recorded: ``8`` and ``8x1`` have equal
    extents. The answer is then the one for an unchanged group, so an aspect or a
    sub-group size that the new kernel adds is still reported."""
    column = {tuple(new): index for index, (new, _) in enumerate(launches)}
    hidden = 0
    for old, answers in launches:
        for (new, _), digit in zip(launches, answers, strict=True):
            if {old[1], new[1]} == {"8", "8x1"}:
                seen = answers[column[new[0], old[1], new[2]]]
                hidden += seen != digit
                digit = seen
            found = compare_sycl_kernel_launch(
                "_ZTS1K", [_row(*old, ranked=False)], [_row(*new, ranked=False)]
            )
            assert {change.kind for change in found} == _kinds(digit), (old, new)
    assert hidden
