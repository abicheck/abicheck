# SPDX-License-Identifier: Apache-2.0
"""Check C++ layout and virtual membership receipts against the Lean L2 inventory."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abiforge.run.c_contract_evidence_audit import read_inventory


@dataclass(frozen=True)
class Claim:
    name: str
    control: str
    changed: str
    observation: str
    diagnostic: str
    verdict: str = "BREAKING"
    floor: str = "L2"


_PERMUTATIONS = {
    "virtual-slots": "type_vtable_changed",
    "base-offsets": "base_class_offset_changed",
    "virtual-base-offsets": "virtual_base_offset_changed",
    "virtual-diamond-offsets": "virtual_base_offset_changed",
    "empty-base-addresses": "base_class_offset_changed",
}
_ROUTES = ("g++-clang", "clang++-clang", "g++-castxml")
_LAYOUT = {
    "tail-padding": (
        Claim(
            "base-tail-padding-address",
            "base-reuse-member-reuse",
            "base-separate-member-reuse",
            "trace",
            "type_field_offset_changed",
        ),
        Claim(
            "overlapping-member-padding-address",
            "base-reuse-member-reuse",
            "base-reuse-member-separate",
            "trace",
            "type_field_offset_changed",
        ),
    ),
    "empty-members": (
        Claim(
            "overlapping-empty-member-identity",
            "repeated-ordered",
            "repeated-swapped",
            "trace",
            "type_field_offset_changed",
        ),
        Claim(
            "overlapping-empty-member-designator-order",
            "distinct-ordered",
            "distinct-swapped",
            "designated_initializer",
            "aggregate_designator_order_changed",
            "API_BREAK",
        ),
    ),
    "mixed-bases": (
        Claim(
            "mixed-empty-base-address-conflict",
            "shared-ordered",
            "shared-swapped",
            "trace",
            "base_class_position_changed",
        ),
    ),
    "nested-padding": (
        Claim(
            "nested-base-tail-padding",
            "prefix-reuse-member-overlap",
            "prefix-separate-member-overlap",
            "trace",
            "type_field_offset_changed",
        ),
        Claim(
            "nested-overlapping-member-tail-padding",
            "prefix-reuse-member-overlap",
            "prefix-reuse-member-ordinary",
            "trace",
            "type_field_offset_changed",
        ),
    ),
}
_MEMBERSHIP = {
    "virtual-membership": (
        Claim(
            "virtual-base-insertion",
            "control-0",
            "virtual-base-insertion-2",
            "frozen_widths",
            "type_base_changed",
        ),
        Claim(
            "virtual-base-removal",
            "control-2",
            "virtual-base-removal-2",
            "frozen_widths",
            "type_base_changed",
        ),
    ),
    "indirect-membership": (
        Claim(
            "indirect-virtual-base-insertion",
            "absent-to-absent",
            "absent-to-left",
            "frozen_branch_widths",
            "type_base_changed",
        ),
        Claim(
            "indirect-virtual-base-removal",
            "left-to-left",
            "left-to-absent",
            "frozen_branch_widths",
            "type_base_changed",
        ),
        Claim(
            "indirect-virtual-base-relocation",
            "left-to-left",
            "left-to-right",
            "frozen_branch_widths",
            "type_base_changed",
        ),
    ),
}


def _load(receipts: Path, name: str) -> dict[str, Any]:
    matches = list(receipts.rglob(f"layout-{name}.json"))
    if len(matches) != 1:
        raise ValueError(
            f"expected exactly one layout-{name}.json receipt, found {len(matches)}"
        )
    result: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
    return result


def _kinds(row: dict[str, Any]) -> set[str]:
    if "L2" in row:
        return {item["kind"] for item in row["L2"]["diagnostics"]}
    if "kinds" in row:
        return set(row["kinds"])
    if "findings" in row:
        return {item[0] for item in row["findings"]}
    return {item["kind"] for item in row["diagnostics"]}


def _verdict(row: dict[str, Any], level: str) -> str:
    verdict: str = row[level]["verdict"] if level in row else row[level.lower()]
    return verdict


def _verify(rows: dict[str, Any], claim: Claim, route: str) -> dict[str, Any]:
    control, changed = rows[claim.control], rows[claim.changed]
    for row, breaking in ((control, False), (changed, claim.floor == "L0")):
        expected = "BREAKING" if breaking else "UNCONFIRMED"
        if _verdict(row, "L0") != expected:
            raise ValueError(f"{claim.name}: expected {expected} from ELF")
        kinds = (
            {item["kind"] for item in row["L0"]["diagnostics"]}
            if "L0" in row
            else set(row.get("l0_kinds", ()))
        )
        if (breaking and claim.diagnostic not in kinds) or (not breaking and kinds):
            raise ValueError(f"{claim.name}: unexpected L0 diagnostics {kinds}")
        if route in _ROUTES and row["L2"]["frontends"] != dict.fromkeys(
            ("old", "new"), route.rsplit("-", 1)[1]
        ):
            raise ValueError(f"{claim.name}: L2 frontend differs from route {route}")
    if (
        _verdict(control, "L2") != "NO_CHANGE"
        or _kinds(control)
        or control.get("compatible") is False
    ):
        raise ValueError(f"{claim.name}: compatible control has unexpected L2 evidence")
    if _verdict(changed, "L2") != claim.verdict or claim.diagnostic not in _kinds(
        changed
    ):
        raise ValueError(f"{claim.name}: unexpected L2 diagnosis")
    before, after = (row[claim.observation] for row in (control, changed))
    if claim.verdict == "API_BREAK":
        if (before["accepted"], after["accepted"]) != (True, False) or (
            control["trace"] != changed["trace"] or not changed["compatible"]
        ):
            raise ValueError(
                f"{claim.name}: source-only change does not preserve binary compatibility"
            )
    elif before == after or changed.get("compatible") is True:
        raise ValueError(
            f"{claim.name}: incompatible replacement did not change the old-client observation"
        )
    return {
        "control": {"case": claim.control, "receipt": control},
        "changed": {"case": claim.changed, "receipt": changed},
    }


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    entries = {}

    def add(claim: Claim, routes: dict[str, Any]) -> None:
        if floors.get(claim.name) != claim.floor:
            raise ValueError(
                f"{claim.name}: expected {claim.floor} in the Lean inventory"
            )
        entries[claim.name] = {
            "lean_floor": claim.floor,
            "contract": "source" if claim.verdict == "API_BREAK" else "binary",
            "native_observation": claim.observation,
            "diagnostic_kind": claim.diagnostic,
            "routes": {
                route: _verify(rows, claim, route) for route, rows in routes.items()
            },
        }

    for family, diagnostic in _PERMUTATIONS.items():
        compilers = ("g++", "clang++") if family == "empty-base-addresses" else ("g++",)
        add(
            Claim(
                family,
                "012",
                "102",
                "decoded",
                diagnostic,
                floor="L0" if family == "virtual-base-offsets" else "L2",
            ),
            {
                compiler: _load(receipts, f"{family}-{compiler}")["rows"]
                for compiler in compilers
            },
        )
    for suite, claims in _LAYOUT.items():
        reports = {route: _load(receipts, f"{suite}-{route}") for route in _ROUTES}
        routes = (
            reports
            if suite == "empty-members"
            else {route: report["rows"] for route, report in reports.items()}
        )
        for claim in claims:
            add(claim, routes)
    for suite, claims in _MEMBERSHIP.items():
        report = _load(receipts, suite)
        for claim in claims:
            add(claim, {"g++": report})
    add(
        Claim(
            "cxx-virtual-diamond-dispatch",
            "left-alpha-beta-gamma-to-alpha-beta-gamma",
            "left-alpha-beta-gamma-to-beta-alpha-gamma",
            "native",
            "type_vtable_changed",
        ),
        {"g++": _load(receipts, "diamond-dispatch")["rows"]},
    )
    return {"inventory_classes": len(floors), "classes": entries}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(args.inventory, args.receipts)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
