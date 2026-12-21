# SPDX-License-Identifier: Apache-2.0
"""Guard the link between Lean's projected witness and the actual pilot domain."""

from __future__ import annotations

from pathlib import Path

import pytest

from abiforge.run.calibration_selection import EXPORT, selection
from abiforge.run.linux_calibration import pilots


def test_minimum_covers_the_evaluator_but_loses_language_families() -> None:
    cases = pilots()
    plan = selection(cases)
    assert plan["selected"] == ["record/break", "record/control", "mixed"]
    assert plan["minimum"] == 3
    assert len(plan["faults"]) == 6
    assert plan["smaller_subsets_checked"] == 1 + 19 + 19 * 18 // 2
    assert plan["family_polarity_lower_bound"] == plan["domain_size"] == 19
    assert set(plan["omitted_cases"]) == cases.keys() - set(plan["selected"])
    assert {"virtual/break", "nested/control", "python/break"} <= set(
        plan["omitted_cases"]
    )


@pytest.mark.parametrize(
    "damage", ["duplicate", "lost_hit", "wrong_fault", "wrong_polarity", "unknown_case"]
)
def test_reject_export_drift_before_building(tmp_path: Path, damage: str) -> None:
    lines = EXPORT.read_text(encoding="utf-8").splitlines()
    if damage == "duplicate":
        lines.append(lines[-1])
    elif damage == "lost_hit":
        lines.pop()
    elif damage == "wrong_fault":
        lines[-1] = "mixed,mixed,always_breaking"
    elif damage == "wrong_polarity":
        lines[-1] = "mixed,break,wrong_entity"
    else:
        lines = [line.replace("record/break", "missing/break") for line in lines]
    broken = tmp_path / "export.csv"
    broken.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError):
        selection(pilots(), broken)


def test_reject_silent_mutation_of_mixed_contract() -> None:
    cases = pilots()
    cases["mixed"] = cases["symbol/break"]
    with pytest.raises(ValueError, match="differs"):
        selection(cases)
