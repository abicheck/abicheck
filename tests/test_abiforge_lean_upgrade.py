# SPDX-License-Identifier: Apache-2.0
"""Packet schedule and observation transfer checks without an external toolchain."""

from __future__ import annotations

from pathlib import Path

import pytest

from abiforge.model.upgrade_minimum import EXPORT, check_transfer, profiles


def test_packet_layout_minimum() -> None:
    grid = profiles()
    assert len(grid) == len({p.id for p in grid}) == 32
    anchors = {p.id: p.layout for p in grid if p.selected}
    # Hand-counted sizes, alignment, field widths and offsets, in bytes.
    assert anchors == {
        "O2-p0-e0-w0": (24, 4, 4, 4, 4, 8, 12),
        "O2-p0-e0-w1": (24, 4, 4, 2, 4, 8, 10),
        "O2-p0-e1-w0": (20, 4, 1, 4, 1, 4, 8),
        "O2-p0-e1-w1": (16, 2, 1, 2, 1, 2, 4),
        "O2-p1-e0-w0": (21, 1, 4, 4, 1, 5, 9),
        "O2-p1-e0-w1": (19, 1, 4, 2, 1, 5, 7),
        "O2-p1-e1-w0": (18, 1, 1, 4, 1, 2, 6),
        "O2-p1-e1-w1": (16, 1, 1, 2, 1, 2, 4),
        "O2-p2-e0-w0": (22, 2, 4, 4, 2, 6, 10),
        "O2-p2-e0-w1": (20, 2, 4, 2, 2, 6, 8),
        "O2-p2-e1-w0": (18, 2, 1, 4, 1, 2, 6),
    }
    assert all(anchors[p.representative] == p.layout for p in grid)
    assert len({p.layout for p in grid}) == 11


@pytest.mark.parametrize(
    "damage", ["header", "missing", "extra", "duplicate", "offset", "representative"]
)
def test_reject_corrupt_export(tmp_path: Path, damage: str) -> None:
    rows = EXPORT.read_text(encoding="utf-8").splitlines()
    if damage == "header":
        rows[0] = "id"
    elif damage == "missing":
        rows.pop()
    elif damage == "extra":
        rows.append(rows[-1])
    elif damage == "duplicate":
        rows[2] = rows[1]
    elif damage == "offset":
        rows[1] = rows[1].replace(",12", ",13")
    else:
        # Even a valid layout-preserving O0 duplicate would inflate the minimum.
        rows[-1] = rows[-1].replace("O2-p0", "O0-p4")
    damaged = tmp_path / "schedule.csv"
    damaged.write_text("\n".join(rows), encoding="utf-8")
    with pytest.raises(ValueError):
        profiles(damaged)


def test_each_layout_local_fault_needs_exactly_one_witness() -> None:
    grid = profiles()
    baseline = {p.id: ("compatible", ()) for p in grid}
    check_transfer(baseline)
    for layout in {p.layout for p in grid}:
        mutant = {
            p.id: ("compatible", ("spurious change",))
            if p.layout == layout
            else baseline[p.id]
            for p in grid
        }
        check_transfer(mutant)
        witnesses = [
            p.layout for p in grid if p.selected and mutant[p.id] != baseline[p.id]
        ]
        assert witnesses == [layout]


def test_unstable_mutant_can_escape_a_reduced_run() -> None:
    grid = profiles()
    baseline = {p.id: ("compatible", ()) for p in grid}
    for omitted in grid:
        if omitted.selected:
            continue
        mutant = {**baseline, omitted.id: ("compatible", ("spurious change",))}
        assert all(mutant[p.id] == baseline[p.id] for p in grid if p.selected)
        with pytest.raises(
            ValueError,
            match=f"{omitted.id} differs from representative {omitted.representative}",
        ):
            check_transfer(mutant)


def test_transfer_requires_the_entire_grid() -> None:
    observations = {p.id: p.layout for p in profiles()}
    with pytest.raises(ValueError, match="domain changed"):
        check_transfer({**observations, "unknown": ()})
    observations.pop("O0-p0-e0-w0")
    with pytest.raises(ValueError, match="domain changed"):
        check_transfer(observations)
