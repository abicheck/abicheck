# SPDX-License-Identifier: Apache-2.0
"""Verify the priority C/C++ evidence floors against native campaign receipts."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from abiforge.run.c_client_contracts import FAMILIES, SOURCE_EFFECTS
from abiforge.run.c_contract_evidence import (
    EXTENDED_VARIADIC_SHAPES,
    VARIADIC_SOURCE_PROFILES,
)

DECLARATIONS = ("c-declaration", "cxx-declaration")


def read_inventory(inventory: Path) -> dict[str, str]:
    with inventory.open(newline="", encoding="utf-8") as stream:
        entries = list(csv.reader(stream))
    floors = dict(entries)
    if len(floors) != len(entries):
        raise ValueError("duplicate witness name in the Lean evidence inventory")
    return floors


def audit(
    inventory: Path, variadic: Path, clients: Path | None, *, backend: str
) -> dict[str, Any]:
    floors = read_inventory(inventory)
    source = json.loads(variadic.read_text(encoding="utf-8"))
    if source["backend"] != backend or (clients is None) != (backend == "castxml"):
        raise ValueError(f"unexpected receipts for {backend}")

    rows = {}
    for name in EXTENDED_VARIADIC_SHAPES:
        control, broken = source["variadic_selectors"][name]
        expectation = [["source_variadic_read_type_changed", "entry", "double", "int"]]
        for case, changed in ((control, False), (broken, True)):
            left, right = case["old_client"]
            if case["protocol_changed"] is not changed or (left != right) != changed:
                raise ValueError(
                    f"{name}: frozen-client observation disagrees with edit"
                )
            for profile in ("L2", "L1+L2", *VARIADIC_SOURCE_PROFILES):
                detected = (
                    changed
                    and backend == "clang"
                    and profile in VARIADIC_SOURCE_PROFILES
                )
                wanted = (
                    ("COMPATIBLE_WITH_RISK", expectation)
                    if detected
                    else ("NO_CHANGE", [])
                )
                report = case["reports"][profile]
                if (report["verdict"], report["findings"]) != wanted:
                    raise ValueError(f"{name}: unexpected {backend} {profile} evidence")
        if control["old_client"][0] != broken["old_client"][0] or control[
            "new_format_client"
        ] != [255, broken["old_client"][1]]:
            raise ValueError(f"{name}: old and new format controls disagree")
        rows[name] = {
            "lean_floor": "L4",
            "observed_floor": "L4" if backend == "clang" else "frozen-client",
            "control": control,
            "incompatible": broken,
        }

    if clients is not None:
        replays = json.loads(clients.read_text(encoding="utf-8"))
        for name in DECLARATIONS:
            cases = replays[name]
            rows[name] = {
                "lean_floor": "L2",
                "observed_floor": "L2",
                "control": cases["control"],
                "incompatible": cases["new"],
            }
            if cases != {
                "control": {
                    "L0": "UNCONFIRMED",
                    "L2": "NO_CHANGE",
                    "old_client_exits": [17, 17],
                },
                "new": {
                    "L0": "UNCONFIRMED",
                    "L2": "BREAKING",
                    "old_client_exits": [17, 29],
                },
            }:
                raise ValueError(f"{name}: unexpected declaration evidence")
        for name in FAMILIES:
            case = replays[name]
            versions = case["versions"]
            floor = "L4" if name in SOURCE_EFFECTS else "frozen-client"
            for candidate, exits in (("control", [17, 17]), ("hidden", [17, 29])):
                effect = SOURCE_EFFECTS.get(name) if candidate == "hidden" else None
                wanted = (
                    [
                        [
                            "source_parameter_effect_changed",
                            "entry",
                            "parameter[0] == 1",
                            *effect,
                        ]
                    ]
                    if effect
                    else []
                )
                if versions[candidate] != {
                    "old_client_exits": exits,
                    "L2": "NO_CHANGE",
                    "L4+L5": "COMPATIBLE_WITH_RISK" if effect else "NO_CHANGE",
                    "L4_findings": wanted,
                }:
                    raise ValueError(f"{name}: unexpected {candidate} evidence")
            rows[name] = {
                "lean_floor": floor,
                "observed_floor": floor,
                "client_sha256": case["client_sha256"],
                "control": versions["control"],
                "incompatible": versions["hidden"],
            }

    for name, row in rows.items():
        if floors.get(name) != row["lean_floor"]:
            raise ValueError(
                f"{name}: Lean floor {floors.get(name)!r} differs from {row['lean_floor']}"
            )
    return {"backend": backend, "inventory_classes": len(floors), "classes": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("variadic", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--clients", type=Path)
    parser.add_argument("--backend", choices=("clang", "castxml"), required=True)
    args = parser.parse_args()
    receipt = audit(args.inventory, args.variadic, args.clients, backend=args.backend)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
