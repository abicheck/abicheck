# SPDX-License-Identifier: Apache-2.0
"""Derive six-factor schedules first, then challenge them with a withheld grid."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.configuration_basis import AXES, Cell, Schedules, plan, predict

REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "research/standard-space/single-factors/configuration-grid.csv"
)
OUTPUTS = ("layout", "joint_symbol", "dialect_symbol")


def _read(data: bytes) -> dict[Cell, tuple[str, str, str]]:
    reader = csv.reader(io.StringIO(data.decode("utf-8")))
    if next(reader, []) != [name for name, _, _ in AXES] + list(OUTPUTS):
        raise ValueError("unexpected configuration grid columns")
    rows = {}
    for row in reader:
        if (
            len(row) != len(AXES) + len(OUTPUTS)
            or not all(row)
            or set(row[: len(AXES)]) - {"0", "1"}
        ):
            raise ValueError("invalid configuration grid row")
        key = Cell(*map(int, row[: len(AXES)]))
        if key in rows:
            raise ValueError(f"duplicate grid row {key}")
        rows[key] = (row[-3], row[-2], row[-1])
    if len(rows) != 2 ** len(AXES):
        raise ValueError("incomplete configuration grid")
    return rows


def _summary(schedules: Schedules) -> dict[str, Any]:
    return {
        "scope": "GCC 14.2.0 x86_64-linux-gnu configuration_grid.py",
        "axes": AXES,
        "separate": {
            "builds": len(schedules.separate),
            "lower_bound": 2**3,  # distinct layouts
            "schedule": schedules.separate,
        },
        "joint": {
            "builds": len(schedules.joint),
            "lower_bound": 2**3 * 2 * 2,  # layouts x joint names x dialect names
            "schedule": schedules.joint,
        },
        "checker_transfer": "unproved",
        "retain_full_grid": True,
    }


def audit(reference: Path = REFERENCE) -> dict[str, Any]:
    """Challenge the claimed bounds and every prediction, even on omitted rows."""
    schedules = plan()
    report = _summary(schedules)
    data = reference.read_bytes()
    rows = _read(data)
    mismatches = [
        {"cell": key, "expected": predict(key), "measured": row}
        for key, row in sorted(rows.items())
        if predict(key) != row
    ]
    separate, joint = schedules
    report.update(
        reference_sha256=hashlib.sha256(data).hexdigest(),
        reference_rows=len(rows),
        mismatches=mismatches,
        checks={
            "all_predictions": not mismatches,
            "separate": (
                len({row[0] for row in rows.values()})
                == len({rows[k][0] for k in separate})
                == len(separate)
                == report["separate"]["lower_bound"]
                and {(k.optimized, k.no_rtti) for k in separate}
                == set(product((0, 1), repeat=2))
                and {k.dialect for k in separate} == {0, 1}
            ),
            "joint": (
                len(set(rows.values()))
                == len({rows[k] for k in joint})
                == len(joint)
                == report["joint"]["lower_bound"]
            ),
        },
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--plan-only", action="store_true")
    modes.add_argument("--reference", type=Path, default=REFERENCE)
    args = parser.parse_args()
    if args.plan_only:
        print(json.dumps(_summary(plan()), indent=2))
        return 0
    result = audit(args.reference)
    print(json.dumps(result, indent=2))
    return int(not all(result["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
