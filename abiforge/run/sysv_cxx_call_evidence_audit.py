# SPDX-License-Identifier: Apache-2.0
"""Audit member pointer and C++ call transport receipts against Lean."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model import (
    sysv_cxx_covariant_returns as covariant,
    sysv_cxx_deleted_moves as moves,
    sysv_cxx_member_pointers as pointers,
    sysv_cxx_member_transport as members,
    sysv_cxx_nested_calls as nested,
    sysv_cxx_special_calls as special,
)
from abiforge.run.c_contract_evidence_audit import read_inventory


def _load(receipts: Path, suite: str) -> dict[str, Any]:
    matches = sorted(receipts.rglob(f"{suite}-summary.json"))
    if len(matches) != 1:
        raise ValueError(
            f"{suite}: expected exactly one native receipt, found {len(matches)}"
        )
    report: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
    return report


def _pair(rows: dict[str, Any], control: str, replacement: str) -> dict[str, Any]:
    return {
        "control": {"case": control, "receipt": rows[control]},
        "replacement": {"case": replacement, "receipt": rows[replacement]},
    }


def _l2(
    rows: dict[str, Any],
    control: str,
    replacement: str,
    diagnostic: str,
    *,
    compatible: bool = False,
    observation: str = "compact",
) -> dict[str, Any]:
    old, new = rows[control], rows[replacement]
    verdict = "COMPATIBLE_WITH_RISK" if compatible else "BREAKING"
    if (
        old["l2"] != "NO_CHANGE"
        or new["l2"] != verdict
        or old["diagnostics"]
        or diagnostic not in {item["kind"] for item in new["diagnostics"]}
        or any(row["l0"] not in {"UNCONFIRMED", "NO_CHANGE"} for row in (old, new))
    ):
        raise ValueError(f"{replacement}: unexpected ELF/header evidence")
    before, after = old[observation], new[observation]
    if before is None or after is None or (before == after) != compatible:
        raise ValueError(
            f"{replacement}: frozen call did not match the declared compatibility"
        )
    return _pair(rows, control, replacement)


def _declared_pointer(receipts: Path) -> dict[str, Any]:
    rows = _load(receipts, "declared-member-adjustment")
    control = "left-first-to-left-first"
    replacement = "left-first-to-right-first"
    old, new = rows[control], rows[replacement]
    if (
        old["old_encoding"] != old["encoding"]
        or new["old_encoding"] != old["encoding"]
        or new["old_encoding"][0] == new["encoding"][0]
        or new["old_encoding"][2] == new["encoding"][2]
        or any(row["l0"] != "UNCONFIRMED" for row in (old, new))
        or (old["l2"], new["l2"]) != ("NO_CHANGE", "BREAKING")
        or old["findings"]
        or "base_class_offset_changed"
        not in {finding[0] for finding in new["findings"]}
    ):
        raise ValueError(
            f"{replacement}: missing member-pointer offset or this adjustment evidence"
        )
    return _pair(rows, control, replacement)


def _hidden_pointer(report: dict[str, Any], target: str, axis: int) -> dict[str, Any]:
    control = "right-virtual"
    rows = report["rows"]
    old, new = rows[control], rows[target]
    symbol = ("choose_data", "choose_method")[axis]
    if (
        any(
            (row["l0"], row["l2"]) != ("UNCONFIRMED", "NO_CHANGE") for row in (old, new)
        )
        or (old["l4_l5"], new["l4_l5"]) != ("NO_CHANGE", "COMPATIBLE_WITH_RISK")
        or old["findings"]
        or [(f[0], f[1]) for f in new["findings"]]
        != [("source_member_pointer_target_changed", symbol)]
    ):
        raise ValueError(f"{target}: source reports did not isolate {symbol}")
    changed = [
        i
        for i, (before, after) in enumerate(
            zip(old["results"], new["results"], strict=True)
        )
        if before != after
    ]
    if (
        changed != [axis]
        or not report["native_pairs"][f"{control}:{control}"]
        or report["native_pairs"][f"{control}:{target}"]
    ):
        raise ValueError(f"{target}: frozen client did not isolate the member value")
    return _pair(rows, control, target)


def _immovable(report: dict[str, Any]) -> dict[str, Any]:
    control = "nontrivial-move-only-to-nontrivial-move-only"
    replacement = "nontrivial-move-only-to-immovable"
    rows = report["rows"]
    old, new = rows[control], rows[replacement]
    # The Declared L2/L4 API break is independent of the compiler-specific
    # binary behavior. The same old client runs against both providers.
    if (
        old["compact"] != [1]
        or new["compact"] != [3]
        or old["clang_provider"] != new["clang_provider"]
        or new["clang_provider"][3:4] != [1]
        or new["l0"] not in {"UNCONFIRMED", "NO_CHANGE"}
        or (new["l2"], new["l4_l5"]) != ("API_BREAK", "API_BREAK")
        or any(
            item["kind"]
            in {
                "value_abi_trait_changed",
                "calling_convention_changed",
                "struct_return_convention_changed",
            }
            for item in new["diagnostics"]
        )
    ):
        raise ValueError(
            f"{replacement}: expected a compiler-specific frozen-client transport difference"
        )
    return _pair(rows, control, replacement)


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    result = {}

    def add(name: str, floor: str, evidence: dict[str, Any]) -> None:
        if floors.get(name) != floor:
            raise ValueError(f"{name}: expected {floor} in the Lean inventory")
        result[name] = {"lean_floor": floor, "evidence": evidence}

    add(pointers.WITNESSES[0], "L2", _declared_pointer(receipts))
    report = _load(receipts, "hidden-member-values")
    add(
        pointers.WITNESSES[1],
        "frozen-client",
        _hidden_pointer(report, "left-virtual", 0),
    )
    add(
        pointers.WITNESSES[2],
        "frozen-client",
        _hidden_pointer(report, "right-direct", 1),
    )

    rows = _load(receipts, "member-transport")
    start = "data-arg-data-first"
    add(
        members.WITNESSES[0],
        "L2",
        _l2(
            rows,
            f"{start}-to-{start}",
            f"{start}-to-method-arg-data-first",
            "func_params_changed",
        ),
    )
    add(
        members.WITNESSES[1],
        "L2",
        _l2(
            rows,
            f"{start}-to-{start}",
            f"{start}-to-data-arg-method-first",
            "type_field_offset_changed",
        ),
    )

    rows = _load(receipts, "nested-calls")
    add(
        nested.WITNESSES[0],
        "L2",
        _l2(
            rows,
            "integer-sse-to-integer-sse",
            "integer-sse-to-sse-integer",
            "type_field_offset_changed",
        ),
    )
    add(
        nested.WITNESSES[1],
        "L2",
        _l2(
            rows,
            "integer-sse-to-integer-sse",
            "integer-sse-to-integer-integer",
            "type_field_type_changed",
        ),
    )

    rows = _load(receipts, "special-calls")["rows"]
    start = "trivial-copy-trivial-destructor"
    add(
        special.WITNESSES[0],
        "L2",
        _l2(
            rows,
            f"{start}-to-{start}",
            f"{start}-to-copy-trivial-destructor",
            "value_abi_trait_changed",
        ),
    )
    add(
        special.WITNESSES[1],
        "L2",
        _l2(
            rows,
            f"{start}-to-{start}",
            f"{start}-to-trivial-copy-destructor",
            "struct_return_convention_changed",
        ),
    )

    report = _load(receipts, "deleted-moves")
    add(
        moves.WITNESSES[0],
        "L2",
        _l2(
            report["rows"],
            "copy-and-move-to-copy-and-move",
            "copy-and-move-to-nontrivial-move-only",
            "value_abi_trait_changed",
        ),
    )
    add(moves.WITNESSES[1], "frozen-client", _immovable(report))

    rows = _load(receipts, "covariant-returns")["rows"]
    for name, hierarchy, compatible in zip(
        covariant.WITNESSES,
        (
            "primary-receiver-primary-result",
            "primary-receiver-secondary-result",
            "virtual-receiver-virtual-result",
        ),
        (True, False, False),
        strict=True,
    ):
        add(
            name,
            "L2",
            _l2(
                rows,
                f"{hierarchy}-token-to-token",
                f"{hierarchy}-token-to-payload",
                "func_return_covariant_narrowed"
                if compatible
                else "func_return_changed",
                compatible=compatible,
            ),
        )
    return {"inventory_classes": len(floors), "classes": result}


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
