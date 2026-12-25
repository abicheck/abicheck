# SPDX-License-Identifier: Apache-2.0
"""The SYCL surface goal and how much of it holds.

``python -m abiforge.model.sycl_goal`` prints one row per family, most used
first. The goal: for every cell of ``model.sycl_space``,

* the generator builds it, and its declarations give the SDK's symbols and type
  facts (``sdk``),
* the Lean model predicts it, and no compiler contradicts the prediction,
* the checker reports what the model predicts, with each header parser
  (``castxml``, ``clang``).

``run/sycl_host_slots.py --write`` records the lanes. A cell that a lane lists
as ``known`` is a recorded false positive and does not count as covered.
``tests/test_sycl_surface_goal.py`` holds the numbers: they may only grow.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from abiforge.model.sycl_space import FAMILIES, cells

RECEIPTS = Path(__file__).resolve().parents[1] / "receipts" / "sycl_surface"
LANES = ("sdk", "castxml", "clang")


def shares() -> dict[str, float]:
    """Each family's part of the published SYCL parameters, by the census."""
    share: dict[str, float] = json.loads((RECEIPTS / "census.json").read_text())[
        "share"
    ]
    return share


def coverage() -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = json.loads(
        (RECEIPTS / "coverage.json").read_text()
    )
    return rows


def totals(rows: Mapping[str, dict[str, Any]], lane: str) -> tuple[int, float]:
    """``(covered cells, covered share of the published parameters)``."""
    space = Counter(cell.family for cell in cells())
    use = shares()
    agree = {name: rows.get(name, {}).get(lane, {}).get("agree", 0) for name in space}
    return sum(agree.values()), sum(
        use[name] * agree[name] / space[name] for name in space
    ) / sum(use.values())


def _percent(share: float) -> str:
    """Rounded down: 100% means every cell."""
    return f"{math.floor(share * 10000 + 1e-6) / 100:.2f}%"


def table() -> str:
    space = Counter(cell.family for cell in cells())
    use, rows = shares(), coverage()
    lines = [
        "| Family | Use | Cells | " + " | ".join(LANES) + " |",
        "|---|---:|---:|" + "---:|" * len(LANES),
    ]
    for name in sorted(FAMILIES, key=lambda name: (-use[name], name)):
        agree = " | ".join(str(rows[name][lane]["agree"]) for lane in LANES)
        lines.append(f"| {name} | {use[name]:.1%} | {space[name]} | {agree} |")
    summary = []
    for lane in LANES:
        covered, weighted = totals(rows, lane)
        summary.append(
            f"{_percent(covered / space.total())} ({_percent(weighted)} by use)"
        )
    lines.append(f"| **All** | 100% | {space.total()} | " + " | ".join(summary) + " |")
    stricter = [
        f"{sum(rows[name][lane]['stricter'] for name in FAMILIES)} ({lane})"
        for lane in LANES
        if lane != "sdk"
    ]
    lines += [
        "",
        "Covered cells whose report is more severe than the least that the model "
        f"proves: {', '.join(stricter)}.",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    print(table())
