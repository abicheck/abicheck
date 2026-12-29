# SPDX-License-Identifier: Apache-2.0
"""Bind native SysV transport receipts to their Lean evidence floors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.run.c_contract_evidence_audit import read_inventory

# Inventory witness, receipt basename before -summary.json, optional profile.
_BOUNDARIES = (
    ("sysv-named-call-allocation-composition", "sysv-call-allocation", None),
    ("sysv-recursive-aggregate-classification", "sysv-aggregate-classification", None),
    (
        "sysv-packed-aggregate-classification",
        "sysv-packed-aggregate-classification",
        None,
    ),
    ("sysv-aggregate-return-composition", "sysv-aggregate-return", None),
    ("sysv-union-transport-composition", "sysv-union-transport", None),
    ("sysv-bit-field-transport-composition", "sysv-bit-field-transport", "flat"),
    ("sysv-nested-bit-field-transport", "sysv-bit-field-transport", "nested"),
    ("sysv-packed-bit-field-transport", "sysv-bit-field-transport", "packed"),
    ("sysv-named-bit-field-signedness", "sysv-signed-bit-field-transport", None),
    ("sysv-x87-transport-composition", "sysv-x87-transport", None),
    ("sysv-variadic-cursor-composition", "sysv-variadic-cursor", None),
    ("sysv-full-width-vector-stack-composition", "sysv-vector-stack", None),
    ("sysv-overaligned-record-stack-composition", "sysv-overaligned-records", None),
    ("sysv-aligned-hidden-result-storage", "sysv-aligned-result", None),
    ("sysv-flexible-array-row-stride", "sysv-flexible-rows", None),
    ("sysv-flexible-array-callback-transport", "sysv-flexible-callbacks", None),
    ("cxx-sysv-invisible-call-composition", "sysv-cxx-invisible-call", None),
)
_UNION_BITS = "sysv-union-bit-field-transport"
_UNNAMED_BITS = "sysv-unnamed-bit-field-transport"
_MEMBERS = {
    "sysv-flexible-callbacks": ("argument", "result", "both"),
    "sysv-overaligned-records": ("direct", "sret"),
}
_FRONTENDS = ("castxml", "clang")
_SUFFIX = "-summary.json"


def _client(case: dict[str, Any], label: str, *, incompatible: bool = True) -> None:
    released, replacement, control = case["frozen_exits"]
    if released != control or (released != replacement) != incompatible:
        raise ValueError(f"{label}: unexpected frozen client results")


def _boundary(
    case: dict[str, Any], label: str, *, floor: str, static_vector: bool = False
) -> None:
    expected_l2 = "BREAKING" if floor == "L2" else "NO_CHANGE"
    if (
        case["L0"] not in {"NO_CHANGE", "UNCONFIRMED"}
        or case["L2"] != expected_l2
        or case["control"] != "NO_CHANGE"
    ):
        raise ValueError(f"{label}: unexpected L0/L2 boundary or compatible control")
    if not static_vector:
        _client(case, label)


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    required = {stem for _, stem, _ in _BOUNDARIES} | {_UNION_BITS, _UNNAMED_BITS}
    indexed: dict[tuple[str, str, str | None], dict[str, Any]] = {}
    for path in sorted(receipts.rglob(f"sysv-*{_SUFFIX}")):
        stem = path.name.removesuffix(_SUFFIX)
        if stem not in required:
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        key = (stem, document["frontend"], document.get("profile"))
        if key in indexed:
            raise ValueError(f"duplicate native transport receipt {key}")
        indexed[key] = document

    def receipt(stem: str, frontend: str, profile: str | None = None) -> dict[str, Any]:
        key = (stem, frontend, profile)
        if key not in indexed:
            raise ValueError(f"missing native transport receipt {key}")
        return indexed[key]

    rows = {}

    def add(name: str, floor: str, evidence: dict[str, Any]) -> None:
        if floors.get(name) != floor:
            raise ValueError(
                f"{name}: Lean floor {floors.get(name)!r} differs from {floor}"
            )
        rows[name] = {"lean_floor": floor, "frontends": evidence}

    for name, stem, profile in _BOUNDARIES:
        evidence = {}
        for frontend in _FRONTENDS:
            document = receipt(stem, frontend, profile)
            boundary = document["boundary"]
            members = _MEMBERS.get(stem)
            static_vector = (
                stem == "sysv-vector-stack" and boundary["frozen_exits"] is None
            )
            if static_vector:
                # Verify compiler lowering on hosts that cannot execute AVX.
                captures = document["captures"]
                if {c["language"] for c in captures} != {"c17", "c++17"} or any(
                    c["checks"]["32"] != 0 or c["static_alignment"].get("32", 0) < 32
                    for c in captures
                ):
                    raise ValueError(
                        f"{name}/{frontend}: missing static vector evidence"
                    )
            if members and boundary.keys() != set(members):
                raise ValueError(
                    f"{name}/{frontend}: missing or unexpected boundary variants"
                )
            for case in boundary.values() if members else (boundary,):
                _boundary(
                    case, f"{name}/{frontend}", floor="L2", static_vector=static_vector
                )
            evidence[frontend] = boundary
        add(name, "L2", evidence)

    for variant, name, floor in (
        ("named", "sysv-union-named-bit-field-transport", "L2"),
        (
            "barrier",
            "sysv-union-zero-width-bit-field-compiler-transport",
            "frozen-client",
        ),
    ):
        evidence = {}
        for frontend in _FRONTENDS:
            case = receipt(_UNION_BITS, frontend)[variant]
            _boundary(case, f"{name}/{frontend}", floor=floor)
            if variant == "barrier" and case["frozen_client_verdict"] != "BREAKING":
                raise ValueError(f"{name}/{frontend}: missing frozen-client verdict")
            evidence[frontend] = case
        add(name, floor, evidence)

    evidence = {}
    for frontend in _FRONTENDS:
        cases = receipt(_UNNAMED_BITS, frontend)["boundary"]
        wanted = {
            (width, old, new)
            for width in (0, 8)
            for old, new in (
                ("gcc", "clang"),
                ("clang", "gcc"),
            )
        }
        if (
            len(cases) != len(wanted)
            or {(case["width"], case["old"], case["new"]) for case in cases} != wanted
        ):
            raise ValueError(
                f"{_UNNAMED_BITS}/{frontend}: incomplete compiler swap matrix"
            )
        for case in cases:
            incompatible = case["width"] == 8
            expected = "BREAKING" if incompatible else "NO_CHANGE"
            if case["L2"] != "NO_CHANGE" or case["frozen_client_verdict"] != expected:
                raise ValueError(
                    f"{_UNNAMED_BITS}/{frontend}: unexpected compiler swap evidence"
                )
            _client(case, f"{_UNNAMED_BITS}/{frontend}", incompatible=incompatible)
        evidence[frontend] = cases
    add("sysv-unnamed-bit-field-compiler-transport", "frozen-client", evidence)

    return {"inventory_classes": len(floors), "classes": rows}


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
