# SPDX-License-Identifier: Apache-2.0
"""Join the Linux inventory, Lean layout probes and detector audit for one profile.

Run from the checkout with a new output directory. The optional SYCL controls
use synthetic artifacts. No host result is evidence of device execution.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model import sycl_operations
from abiforge.model.array_address import ADDRESS, address_witnesses
from abiforge.model.linux_coverage_map import layout_transition_coverage
from abiforge.run import (
    configuration_basis,
    detector_audit,
    detector_transfer,
    operation_inventory,
    recursive_layout,
    selection_certificate,
)

# Preserve the two Lean witnesses and challenge their unchanged-signedness
# assumption. Chosen before compiling or examining any particular replay.
INTERACTION = ((False, False, 2), (True, True, 2))


def retention(report: dict[str, Any]) -> dict[str, Any]:
    """Compare schedules against the same directed matrix, without pruning it."""
    trials = report["trials"]
    layout_transition_coverage(trials)
    pairs = [(tuple(t["old"]), tuple(t["new"])) for t in trials]
    selected = {i for i, t in enumerate(trials) if t["selected"]}
    if {pairs[i] for i in selected} != set(address_witnesses()):
        raise ValueError("detector schedule disagrees with Lean")
    expanded = selected | {pairs.index(INTERACTION)}
    passed = {i for i, t in enumerate(trials) if t["status"] == "passed"}
    matrix = report["fault_matrix"]
    if set(matrix) != set(detector_audit.FAULTS):
        raise ValueError("incomplete fault inventory")
    lost = []
    remaining = []
    undetected = []
    for name, row in matrix.items():
        hits = set(row["detected_by"])
        if not hits <= passed or hits & selected != set(row["selected_hits"]):
            raise ValueError(f"invalid fault evidence for {name}")
        if not hits:
            undetected.append(name)
        elif not hits & selected:
            lost.append(name)
            if not hits & expanded:
                remaining.append(name)
    return {
        "reference_complete": len(passed) == len(trials),
        "undetected_in_reference": sorted(undetected),
        "lost_with_two": sorted(lost) if len(passed) == len(trials) else None,
        "additional_transition": INTERACTION,
        "lost_with_three": sorted(remaining) if len(passed) == len(trials) else None,
        "checker_transfer": "unproved",
        "retain_full_matrix": True,
    }


def sycl_controls(root: Path) -> dict[str, Any]:
    """Run declared host fixtures in fresh directories, retaining the raw receipts."""
    results = {}
    for module in ("sycl_images", "sycl_plugins"):
        out = root / module
        subprocess.run(
            [sys.executable, "-m", f"abiforge.run.{module}", str(out)], check=True
        )
        rows = json.loads((out / "receipt.json").read_text())
        if not rows or not all(row["matches"] for row in rows.values()):
            raise ValueError(f"invalid {module} control")
        linked = {
            w.obligation.operation: list(w.edits)
            for w in sycl_operations.WITNESSES
            if w.profile == sycl_operations.HOST_FIXTURE
            and w.campaign == f"{module}.main"
        }
        if not linked or any(
            not edits or set(edits) - rows.keys() for edits in linked.values()
        ):
            raise ValueError(f"missing declared {module} controls")
        results[module] = {
            "cases": len(rows),
            "receipt": f"{module}/receipt.json",
            "linked_controls": linked,
        }
    return results


def run(
    out: Path, compiler: str, standard: str, backend: str, *, sycl_host: bool
) -> bool:
    out.mkdir(parents=True)
    inventory = operation_inventory.inventory()
    if (
        inventory["scope"] != ADDRESS.contract
        or ADDRESS.operation not in inventory["operations"]
    ):
        raise ValueError("address obligation is outside this inventory")
    layout = recursive_layout.measure(compiler, standard)
    with tempfile.TemporaryDirectory() as tmp:
        audit = detector_audit.campaign(Path(tmp), compiler, backend, standard)
    if (
        layout["operation"] != audit["operation"]
        or audit["operation"] != ADDRESS.operation
    ):
        raise ValueError("mismatched operation")
    selection = retention(audit)
    checks = {
        "layout": all(row["matches"] for row in layout["comparisons"]),
        "baseline_and_controls": detector_audit.baseline_passed(audit),
        "seeded_faults": not selection["undetected_in_reference"],
    }
    # Only a complete D1 replay can justify a finite minimum. Keep the
    # original evidence even when the proof cannot be constructed.
    certificate = None
    reason = None
    if checks["baseline_and_controls"] and checks["seeded_faults"]:
        try:
            certificate = selection_certificate.certify(audit)
        except ValueError as exc:
            reason = str(exc)
    else:
        reason = "incomplete D1 evidence or undetected reference fault"
    checks["selection_certificate"] = certificate is not None

    # These are independent experiments. In particular the grid has its own
    # pinned C++ compiler profile, even when the detector is run in C mode.
    configurations = configuration_basis.audit()
    transfer = detector_transfer.audit()
    checks["configuration_basis"] = all(configurations["checks"].values())
    checks["detector_transfer"] = transfer["passed"]
    sycl = sycl_operations.inventory()
    sycl["device_execution"] = "not exercised"
    sycl["host_controls"] = sycl_controls(out) if sycl_host else None
    report = {
        "inventory": inventory,
        "profile": {k: audit[k] for k in ("compiler", "target", "standard", "backend")},
        "operation": ADDRESS.operation,
        "layout": layout,
        "detector": audit,
        "retention": selection,
        "selection_certificate": certificate,
        "selection_unavailable": reason,
        "configuration_basis": configurations,
        "detector_transfer": transfer,
        "checks": checks,
        "sycl": sycl,
    }
    (out / "audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"checks": checks, "retention": selection}, indent=2))
    return all(checks.values())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for reports")
    parser.add_argument("--cc", help="compiler driver, defaults to gcc or g++")
    parser.add_argument("--std", choices=("c17", "c++17"), default="c17")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--sycl-host",
        action="store_true",
        help="also test synthetic SPIR-V images and PI/UR plugins",
    )
    args = parser.parse_args()
    compiler = args.cc or ("gcc" if args.std == "c17" else "g++")
    return int(
        not run(args.out, compiler, args.std, args.backend, sycl_host=args.sycl_host)
    )


if __name__ == "__main__":
    raise SystemExit(main())
