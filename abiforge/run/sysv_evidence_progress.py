# SPDX-License-Identifier: Apache-2.0
"""Count verified SysV classes across independent native audit reports."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.run.c_contract_evidence_audit import read_inventory


def summarize(inventory: Path, reports: list[Path]) -> dict[str, Any]:
    floors = read_inventory(inventory)
    verified: dict[str, str] = {}
    compiler_only: dict[str, str] = {}
    for path in reports:
        report = json.loads(path.read_text(encoding="utf-8"))
        if report["inventory_classes"] != len(floors):
            raise ValueError(f"{path.name}: inventory size differs from Lean")
        for key, destination in (
            ("classes", verified),
            ("compiler_only", compiler_only),
        ):
            for name, row in report.get(key, {}).items():
                previous = verified.get(name) or compiler_only.get(name)
                if previous:
                    raise ValueError(
                        f"{name}: duplicate audit in {previous} and {path.name}"
                    )
                if name not in floors or row["lean_floor"] != floors[name]:
                    raise ValueError(f"{name}: audit floor differs from Lean")
                destination[name] = path.name

    by_floor: dict[str, dict[str, int]] = {}
    pending = {}
    for name, floor in floors.items():
        counts = by_floor.setdefault(
            floor, {"inventory": 0, "verified": 0, "pending": 0}
        )
        counts["inventory"] += 1
        if name in verified:
            counts["verified"] += 1
        else:
            counts["pending"] += 1
            pending[name] = floor
    return {
        "inventory_classes": len(floors),
        "verified_classes": len(verified),
        "pending_classes": len(pending),
        "by_floor": by_floor,
        "verified_reports": verified,
        "compiler_only_reports": compiler_only,
        "pending": pending,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument(
        "--require-accounted",
        action="store_true",
        help="require a receipt for every class, including compiler-only ISA observations",
    )
    args = parser.parse_args()
    result = summarize(args.inventory, args.reports)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.require_accounted:
        missing = result["pending"].keys() - result["compiler_only_reports"].keys()
        if missing:
            parser.error("missing receipts for: " + ", ".join(sorted(missing)))


if __name__ == "__main__":
    main()
