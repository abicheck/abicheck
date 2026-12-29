# SPDX-License-Identifier: Apache-2.0
"""Check SysV construction, destruction and secondary dispatch evidence floors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model import (
    sysv_cxx_method_vcall as method,
    sysv_cxx_secondary_destructors as destructors,
    sysv_cxx_vtt_dispatch as construction,
    sysv_cxx_vtt_lifetime as lifetime,
    sysv_cxx_vtt_nested as nested,
)
from abiforge.run.c_contract_evidence_audit import read_inventory


def _load(receipts: Path, name: str) -> dict[str, Any]:
    filename = f"{name}-summary.json"
    matches = sorted(receipts.rglob(filename))
    if len(matches) != 1:
        raise ValueError(f"expected exactly one {filename}, found {len(matches)}")
    result: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
    return result


def _named(
    rows: dict[str, Any], control: str, edits: tuple[str, ...]
) -> dict[str, Any]:
    stable = rows[control]
    before, after = stable["native"]
    if (
        before != after
        or stable["named_diagnostics"]
        or stable["named_l0"] == "BREAKING"
    ):
        raise ValueError(f"{control}: unexpected named VTT control")
    for edit in edits:
        case = rows[edit]
        before, after = case["native"]
        if (
            before == after
            or not case["named_diagnostics"]
            or case["named_l0"] != "BREAKING"
        ):
            raise ValueError(
                f"{edit}: named VTT did not distinguish the incompatible route"
            )
    return {"control": stable, "incompatible": {edit: rows[edit] for edit in edits}}


def _local(
    rows: dict[str, Any],
    control: str,
    edits: tuple[str, ...],
    *,
    nested_routes: bool = False,
) -> dict[str, Any]:
    def read(name: str) -> tuple[list[Any], str, str, int, list[Any]]:
        case = rows[name]
        if nested_routes:
            l2 = case["local_l2"]
            return (
                case["local_native"],
                l2["verdict"],
                l2["assurance"],
                l2["exit"],
                l2["declined"],
            )
        return (
            case["native"],
            case["stripped_l2"],
            case["stripped_assurance"],
            case["stripped_strict_exit"],
            case["stripped_declines"],
        )

    (before, after), verdict, assurance, exit_code, _ = read(control)
    if (
        before != after
        or verdict == "BREAKING"
        or (assurance, exit_code) != ("complete", 0)
    ):
        raise ValueError(f"{control}: unexpected compatible local VTT control")
    for edit in edits:
        (before, after), verdict, assurance, exit_code, declined = read(edit)
        if (
            before == after
            or not declined
            or (verdict, assurance, exit_code) != ("NO_CHANGE", "partial", 1)
        ):
            raise ValueError(f"{edit}: unexpected local VTT boundary")

    return {
        "control": rows[control],
        "incompatible": {edit: rows[edit] for edit in edits},
    }


def _thunk_export(
    rows: dict[str, Any], edit: str, thunk: str, destructor: str
) -> dict[str, Any]:
    control, changed = rows["00"], rows[edit]
    if (
        control["diagnostics"]
        or set(control["loader_codes"].values()) != {0}
        or changed["trace"] != control["trace"]
        or changed["l0"] != "BREAKING"
        or set(changed["diagnostics"]) != {destructor}
        or changed["loader_codes"] != {**control["loader_codes"], thunk: 127}
    ):
        raise ValueError(f"{thunk}: unexpected named-export binding evidence")
    return {"control": control, "incompatible": changed}


def _hidden_slot(rows: dict[str, Any], edit: str, slot: int) -> dict[str, Any]:
    report = {}
    for compiler in ("g++", "clang++"):
        control, changed = (rows[compiler][case] for case in ("00", edit))
        if any(
            case["l2"] != "NO_CHANGE" or case["assurance"] != "partial"
            for case in (control, changed)
        ):
            raise ValueError(
                f"{compiler}/{edit}: L2 unexpectedly distinguished the slot pair"
            )
        offsets = [
            i
            for i, (before, after) in enumerate(
                zip(control["native"], changed["native"], strict=True)
            )
            if before != after
        ]
        if offsets != [slot] or not changed["declined"]:
            raise ValueError(
                f"{compiler}/{edit}: frozen client did not isolate destructor slot {slot}"
            )
        report[compiler] = {"control": control, "incompatible": changed}
    return report


def _vcall(rows: dict[str, Any], pair_key: str) -> dict[str, Any]:
    report = {}
    for compiler in ("g++", "clang++"):
        indexed = {case[pair_key]: case for case in rows[compiler]}
        if len(rows[compiler]) != 4 or indexed.keys() != {"00", "01", "10", "11"}:
            raise ValueError(f"{compiler}: incomplete vcall direction matrix")
        for pair, case in indexed.items():
            trace = case["trace"]
            mid = len(trace) // 2
            changed = pair[0] != pair[1]
            if (
                case["l2"] != "NO_CHANGE"
                or case["assurance"] != ("partial" if changed else "complete")
                or bool(case["declined"]) != changed
                or (trace[:mid] != trace[mid:]) != changed
            ):
                raise ValueError(f"{compiler}/{pair}: unexpected vcall replay evidence")
        report[compiler] = indexed
    return report


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    result = {}

    def add(name: str, floor: str, evidence: dict[str, Any]) -> None:
        if floors.get(name) != floor:
            raise ValueError(
                f"{name}: Lean floor {floors.get(name)!r} differs from {floor}"
            )
        result[name] = {"lean_floor": floor, "evidence": evidence}

    rows = _load(receipts, "construction-dispatch")
    add(
        construction.NAMED_WITNESS,
        "L0",
        _named(rows, "old-to-relink", ("old-to-vtt-entry", "vtt-entry-to-old")),
    )
    observed = _local(rows, "old-to-old", ("old-to-vtt-entry", "vtt-entry-to-old"))
    # The compatible relink has the same partial assurance as the real break.
    relink = rows["old-to-relink"]
    if relink["native"][0] != relink["native"][1] or (
        relink["stripped_l2"],
        relink["stripped_assurance"],
        relink["stripped_strict_exit"],
    ) != ("NO_CHANGE", "partial", 1):
        raise ValueError("old-to-relink: missing compatible partial-assurance control")
    add(
        construction.STRIPPED_WITNESS,
        "frozen-client",
        {**observed, "compatible_relink": relink},
    )

    rows = _load(receipts, "lifetime")
    changes = ("00-to-01", "00-to-10", "00-to-11")
    add(lifetime.NAMED_WITNESS, "L0", _named(rows, "00-to-00", changes))
    add(lifetime.STRIPPED_WITNESS, "frozen-client", _local(rows, "00-to-00", changes))

    rows = _load(receipts, "nested")
    add(
        nested.EXPORTED_WITNESS,
        "L0",
        {
            compiler: _named(
                rows,
                f"{compiler}-00-to-00",
                tuple(f"{compiler}-{case}" for case in changes),
            )
            for compiler in ("gcc", "clang")
        },
    )
    add(
        nested.LOCAL_WITNESS,
        "frozen-client",
        _local(
            rows,
            "gcc-00-to-00",
            tuple(f"gcc-{case}" for case in changes),
            nested_routes=True,
        ),
    )

    for suite, exports, hidden, thunks in (
        (
            "secondary-destructor",
            destructors.EXPORT_WITNESSES,
            destructors.HIDDEN_WITNESSES,
            destructors.SYMBOLS,
        ),
        (
            "virtual-secondary-destructor",
            destructors.VIRTUAL_EXPORT_WITNESSES,
            destructors.VIRTUAL_HIDDEN_WITNESSES[:2],
            destructors.VIRTUAL_SYMBOLS,
        ),
    ):
        rows = _load(receipts, suite)
        for slot, edit in enumerate(("10", "01")):
            destructor = ("_ZN1DD1Ev", "_ZN1DD0Ev")[slot]
            add(
                exports[slot],
                "L0",
                _thunk_export(rows["exports"], edit, thunks[slot], destructor),
            )
            add(hidden[slot], "frozen-client", _hidden_slot(rows["hidden"], edit, slot))
    add(
        destructors.VIRTUAL_HIDDEN_WITNESSES[2],
        "frozen-client",
        _vcall(_load(receipts, "secondary-destructor-vcall"), "profile"),
    )
    add(
        method.WITNESS,
        "frozen-client",
        _vcall(_load(receipts, "secondary-method-vcall"), "pair"),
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
