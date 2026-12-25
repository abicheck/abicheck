# SPDX-License-Identifier: Apache-2.0
"""The SYCL device-interface goal: a part of its own next to ``model/sycl_goal.py``.

``python -m abiforge.model.sycl_device_goal`` prints one row per family, most used
first. The goal: on every cell of ``model/sycl_device_space.py`` the checker reports
what the Lean model predicts. ``run/sycl_device_cells.py --write`` records the
lanes, and ``tests/test_sycl_device_interface.py`` holds the numbers: they may only
grow.
"""

from __future__ import annotations

import json
from pathlib import Path

from abiforge.model.sycl_device_space import FAMILIES, cell_count

RECEIPT = (
    Path(__file__).resolve().parents[1] / "receipts/sycl_surface/device_coverage.json"
)
LANES = ("binary", "headers", "sdk")


def coverage() -> dict[str, dict[str, dict[str, int]]]:
    rows: dict[str, dict[str, dict[str, int]]] = json.loads(RECEIPT.read_text())
    return rows


def total(lane: str, column: str = "agree") -> int:
    return sum(lanes[lane][column] for lanes in coverage().values())


def table() -> str:
    rows = coverage()
    space = sum(map(cell_count, FAMILIES))
    lines = [
        "| Family | Cells | " + " | ".join(LANES) + " |",
        "|---|---:|" + "---:|" * len(LANES),
    ]
    for family in FAMILIES:
        agree = " | ".join(str(rows[family][lane]["agree"]) for lane in LANES)
        lines.append(f"| {family} | {cell_count(family)} | {agree} |")
    totals = " | ".join(
        f"{total(lane)} ({total(lane) * 10000 // space / 100:.2f}%)" for lane in LANES
    )
    lines.append(f"| **All** | {space} | {totals} |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(table())
