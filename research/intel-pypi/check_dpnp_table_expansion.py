# SPDX-License-Identifier: Apache-2.0
"""Verify the public template expansions of DPNP operation tables."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from abicheck.model.concept_constraint import ASSERTION_INVENTORY
from abicheck.serialization import load_snapshot

_INTERFACE = "dpnp/backend/include/dpnp_iface.hpp"
_OPERATION = re.compile(r"^\s*MACRO_[A-Z0-9_]+_OP\s*\(\s*(dpnp_\w+)\s*,", re.MULTILINE)
_TEMPLATE = re.compile(r"^template (dpnp_\w+)\(")


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(receipt: Path, plan: Path, wheel_headers: Path) -> dict[str, Any]:
    row = json.loads(receipt.read_bytes())
    if row["project"] != "dpnp":
        raise ValueError("The receipt must be for a DPNP pair")
    with plan.open(encoding="utf-8") as stream:
        planned = [
            item
            for item in map(json.loads, stream)
            if all(item[side] == row[side] for side in ("old", "new"))
        ]
    if len(planned) != 1:
        raise ValueError("Expected one plan row matching both pinned wheels")
    entries: dict[str, dict[str, Any]] = {
        entry: {}
        for entry in planned[0]["changed_headers"]
        if Path(entry).name.startswith("dpnp_gen_")
    }
    if not entries:
        raise ValueError("No changed operation tables in the plan row")
    comparison = row["constraint_comparison"]
    batches = comparison.get("batches", [comparison])
    interface = [
        batch
        for batch in batches
        if batch["status"] == "reported"
        and _INTERFACE in batch["entries"]
        and batch.get("comparison_scope") == "clang_constraint_tables"
    ]
    if len(interface) != 1:
        raise ValueError("Expected one completed dpnp_iface.hpp constraint batch")
    snapshots = {}
    for side in ("old", "new"):
        dump = interface[0]["dumps"][side]
        deps = dump.get("dependencies", {})
        if deps.get("status") != "recorded":
            raise ValueError(f"Missing compiler dependencies for {side}")
        wheel = wheel_headers / row[side]["filename"]
        if not (wheel / _INTERFACE).is_file():
            raise ValueError(f"Missing unpacked header tree for {side}: {wheel}")
        snapshot = Path(dump["argv"][-1])
        table = load_snapshot(snapshot).cxx_concept_constraints or {}
        if ASSERTION_INVENTORY not in table:
            raise ValueError(f"Missing constraint inventory for {side}")
        known = {match.group(1) for key in table if (match := _TEMPLATE.match(key))}
        snapshots[side] = _digest(snapshot)
        for entry, sides in entries.items():
            header = wheel / entry
            in_dependency_list = entry in deps["wheel_entries"]
            if not header.is_file():
                sides[side] = {
                    "status": "incomplete" if in_dependency_list else "entry_absent"
                }
                continue
            names = set(_OPERATION.findall(header.read_text(encoding="utf-8")))
            observed = names & known
            sides[side] = {
                "status": "observed"
                if names and observed == names and in_dependency_list
                else "incomplete",
                "operations": len(names),
                "observed": len(observed),
                "missing": sorted(names - observed),
                "source_sha256": _digest(header),
                "dependency_member": in_dependency_list,
            }
    return {
        "run": receipt.parent.name,
        "frontend": row["probe_frontend"],
        "pair": {side: row[side]["filename"] for side in ("old", "new")},
        "receipt_sha256": _digest(receipt),
        "snapshots": snapshots,
        "tables": entries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--wheel-headers", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = check(args.receipt, args.plan, args.wheel_headers)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return int(
        any(
            not any(v["status"] == "observed" for v in sides.values())
            or any(v["status"] == "incomplete" for v in sides.values())
            for sides in result["tables"].values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
