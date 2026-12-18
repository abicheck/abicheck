# SPDX-License-Identifier: Apache-2.0
"""Exercise G1 against the independent six-axis compiler experiment."""

from __future__ import annotations

import csv
import json
import runpy
import sys
from itertools import product
from pathlib import Path

import pytest

from abiforge.model.configuration_basis import AXES, effective, plan
from abiforge.run.configuration_basis import REFERENCE, audit, main


def test_python_schedule_matches_lean_export() -> None:
    fixture = (
        Path(__file__).resolve().parents[1] / "formal/fixtures/configuration_basis.csv"
    )
    with fixture.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        assert next(rows) == ["schedule", *(axis[0] for axis in AXES)]
        assert list(rows) == [
            [name, *map(str, cell)]
            for name, cells in plan()._asdict().items()
            for cell in cells
        ]


def test_schedules_retain_their_named_observations() -> None:
    separate, joint = plan()
    grid = runpy.run_path(str(REFERENCE.with_name("configuration_grid.py")))
    assert AXES == grid["AXES"]
    rows = grid["load_baseline"]()

    # Independent reference measurements supply lower bounds. Every omitted
    # projection must remain represented and no witness may be redundant.
    layouts = {r["layout"] for r in rows.values()}
    assert len(layouts) == len(separate) == 8
    assert {rows[k]["layout"] for k in separate} == layouts
    assert {(k[1], k[4]) for k in separate} == {(k[1], k[4]) for k in rows}
    assert {k[0] for k in separate} == {k[0] for k in rows}
    outcomes = {tuple(r.values()) for r in rows.values()}
    assert len(outcomes) == len(joint) == 32
    assert {tuple(rows[k].values()) for k in joint} == outcomes
    assert len({tuple(rows[k].values()) for k in separate}) < len(outcomes)
    # The joint schedule covers both names but omits two distinct flag pairs.
    assert {(k[1], k[4]) for k in joint} == {(0, 0), (1, 1)}
    assert all(audit()["checks"].values())


def test_flag_precedence_requires_all_six_known_settings() -> None:
    for bits in product((0, 1), repeat=6):
        last = tuple(axis[bit + 1] for axis, bit in zip(AXES, bits, strict=True))
        first = tuple(axis[2 - bit] for axis, bit in zip(AXES, bits, strict=True))
        assert effective(first + last) == bits
        assert effective(last + first) != bits
        assert effective(last[:-1]) is None
        assert effective((*last, "-fno-exceptions")) is None


def test_prebuild_schedule_uses_no_reference(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_read(path: Path) -> bytes:
        raise AssertionError(f"unexpected read of {path}")

    monkeypatch.setattr(Path, "read_bytes", fail_read)
    monkeypatch.setattr(sys, "argv", ["configuration_basis", "--plan-only"])
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert "checks" not in result
    assert len(result["separate"]["schedule"]) == 8
    assert len(result["joint"]["schedule"]) == 32
    assert result["retain_full_grid"] and result["checker_transfer"] == "unproved"


def test_omitted_context_cannot_silently_change_symbol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Optimization without disabling RTTI should still give joint(int).
    # Replace this outcome by another existing triple so mere set coverage
    # cannot detect the newly distinguishing context.
    key = (0, 1, 0, 0, 0, 0)
    assert all(key not in schedule for schedule in plan())
    with REFERENCE.open(encoding="utf-8") as src:
        rows = list(csv.reader(src))
    for row in rows[1:]:
        if tuple(map(int, row[:6])) == key:
            row[7] = "joint(long)"
    altered = tmp_path / "altered.csv"
    with altered.open("w", newline="", encoding="utf-8") as out:
        csv.writer(out).writerows(rows)
    monkeypatch.setattr(
        sys, "argv", ["configuration_basis", "--reference", str(altered)]
    )
    assert main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result["checks"] == {
        "all_predictions": False,
        "separate": True,
        "joint": True,
    }
    assert [item["cell"] for item in result["mismatches"]] == [list(key)]
    assert result["retain_full_grid"]


@pytest.mark.parametrize("issue", ["duplicate", "incomplete", "invalid", "unexpected"])
def test_unusable_measurements_cannot_validate_a_schedule(
    tmp_path: Path, issue: str
) -> None:
    lines = REFERENCE.read_text(encoding="utf-8").splitlines()
    if issue == "duplicate":
        lines[-1] = lines[1]
    elif issue == "incomplete":
        lines.pop()
    elif issue == "invalid":
        lines[1] = "2" + lines[1][1:]
    else:
        lines[0] += ",extra"
    broken = tmp_path / "broken.csv"
    broken.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match=issue):
        audit(broken)
