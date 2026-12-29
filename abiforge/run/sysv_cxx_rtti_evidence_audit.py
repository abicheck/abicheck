# SPDX-License-Identifier: Apache-2.0
"""Check Linux C++ RTTI and exception evidence floors using native receipts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model import sysv_cxx_casts as casts, sysv_cxx_exceptions as exceptions
from abiforge.run.c_contract_evidence_audit import read_inventory

_STATIC = {"l0": "UNCONFIRMED", "l2": "NO_CHANGE", "l4_l5": "NO_CHANGE"}
_MATRICES = (
    (
        "nested-rethrow",
        "original-during:original-during",
        "original-during:replacement-during",
    ),
    ("exception-retention", "retain-00:retain-00", "retain-00:retain-10"),
    (
        "exception-destruction-thread",
        "worker-drop:worker-drain",
        "worker-drop:main-drain",
    ),
    ("exception-unload", "nodelete:keep-handle", "nodelete:unload"),
)
_DIAMONDS = (
    (exceptions.DIAMOND_CATCH, "diamond", "diamond-11", "diamond-01", "BREAKING"),
    (
        exceptions.DIAMOND_ACCESS_CATCH,
        "diamond-access",
        "access-01",
        "access-00",
        "API_BREAK",
    ),
    (
        exceptions.DIAMOND_JOINT_CATCH,
        "diamond-joint",
        "joint-1111",
        "joint-0011",
        "BREAKING",
    ),
    (
        exceptions.DIAMOND_PRIVATE_CATCH,
        "diamond-ranked-access",
        "ranked-access-02",
        "ranked-access-22",
        "API_BREAK",
    ),
    (
        exceptions.DIAMOND_RANKED_JOINT_CATCH,
        "diamond-ranked-joint",
        "ranked-joint-1102",
        "ranked-joint-0022",
        "BREAKING",
    ),
    (
        exceptions.DIAMOND_OUTER_ACCESS_CATCH,
        "diamond-outer-access",
        "outer-access-0000",
        "outer-access-2200",
        "API_BREAK",
    ),
    (
        exceptions.DIAMOND_FULL_RUNTIME_CATCH,
        "diamond-full-runtime",
        "full-runtime-110000",
        "full-runtime-012001",
        "BREAKING",
    ),
)


def _read(path: Path) -> dict[str, Any]:
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return report


def _single(receipts: Path, name: str) -> dict[str, Any]:
    matches = sorted(receipts.rglob(f"{name}-summary.json"))
    if len(matches) != 1:
        raise ValueError(f"expected one {name} receipt, found {len(matches)}")
    return _read(matches[0])


def _compilers(receipts: Path, name: str) -> dict[str, dict[str, Any]]:
    rows = [_read(path) for path in sorted(receipts.rglob(f"{name}-summary.json"))]
    indexed = {row["compiler"]: row for row in rows}
    if len(rows) != 2 or indexed.keys() != {"g++", "clang++"}:
        raise ValueError(f"{name}: expected one GCC and one Clang receipt")
    return indexed


def _pair(rows: dict[str, Any], control: str, incompatible: str) -> dict[str, Any]:
    return {
        "control": {"case": control, "observation": rows[control]},
        "incompatible": {"case": incompatible, "observation": rows[incompatible]},
    }


def _cast(rows: dict[str, Any], mode: str) -> dict[str, Any]:
    control, broken = (
        ("0-to-1", "3-to-1") if mode == casts.HIDDEN else ("3-to-3", "3-to-1")
    )
    same, changed = rows[control], rows[broken]
    if (
        same["lost_targets"]
        or changed["lost_targets"] != ["Right"]
        or same["complete_object_cast"] != changed["complete_object_cast"]
        or changed["old_casts"] != [11, 22]
        or changed["replacement_casts"] != [11, 0]
    ):
        raise ValueError(f"{mode}: old client did not isolate the lost cross-cast")
    if mode == casts.HIDDEN:
        if any(
            row["l0"] != "UNCONFIRMED" or row["l2"] != "NO_CHANGE"
            for row in (same, changed)
        ) or (
            same["l4_l5"] != changed["l4_l5"]
            or same["source_findings"] != changed["source_findings"]
        ):
            raise ValueError(
                f"{mode}: static evidence differs between compatible and incompatible casts"
            )
    elif mode == casts.EXPORTED:
        if (
            same["l0_findings"]
            or changed["l0"] != "BREAKING"
            or not changed["l0_findings"]
        ):
            raise ValueError(f"{mode}: missing L0 inheritance diagnosis")
    elif (
        same["l2"] != "NO_CHANGE"
        or (changed["l0"], changed["l2"]) != ("UNCONFIRMED", "API_BREAK")
        or not changed["l2_findings"]
    ):
        raise ValueError(f"{mode}: missing L2 inheritance diagnosis")
    return _pair(rows, control, broken)


def _cleanup(report: dict[str, Any], changed: str, axis: int) -> dict[str, Any]:
    released = report["released"]
    rows = report["rows"]
    before, after = rows[released], rows[changed]
    if any(
        {level: case[level] for level in _STATIC} != _STATIC for case in (before, after)
    ):
        raise ValueError(f"{changed}: static evidence differs")
    differing = [
        index
        for index, (left, right) in enumerate(
            zip(before["observations"], after["observations"], strict=True)
        )
        if left != right
    ]
    pairs = report["native_pairs"]
    if (
        differing != [axis]
        or not pairs[f"{released}:{released}"]
        or pairs[f"{released}:{changed}"]
    ):
        raise ValueError(
            f"{changed}: the client did not isolate the expected lifecycle observation"
        )
    return _pair(rows, released, changed)


def _hidden_matrix(
    receipts: Path, name: str, control: str, broken: str
) -> dict[str, Any]:
    result = {}
    for compiler, report in _compilers(receipts, name).items():
        pairs = report["pairs"]

        # Interleaved old/new values. For thread, compare the executing thread.
        # For unload, compare residency. The other matrices use the entire trace.
        def matches(pair: list[int]) -> bool:
            return (
                pair[0] == pair[1]
                if name in {"exception-destruction-thread", "exception-unload"}
                else pair[::2] == pair[1::2]
            )

        if not matches(pairs[control]) or matches(pairs[broken]):
            raise ValueError(f"{name}/{compiler}: unexpected old-client outcomes")
        participants = set((*control.split(":"), *broken.split(":")))
        static = {side: report["comparisons"][side] for side in sorted(participants)}
        for side, case in static.items():
            rethrow_break = name == "nested-rethrow" and side == broken.split(":")[1]
            expected = (
                {**_STATIC, "l4_l5": "COMPATIBLE_WITH_RISK"}
                if rethrow_break
                else _STATIC
            )
            if {level: case[level] for level in _STATIC} != expected or [
                finding["kind"] for finding in case.get("source_diagnostics", [])
            ] != (["source_parameter_effect_changed"] if rethrow_break else []):
                raise ValueError(
                    f"{name}/{compiler}: unexpected static evidence for {side}"
                )
        result[compiler] = {**_pair(pairs, control, broken), "comparisons": static}
    return result


def _base(rows: dict[str, Any], mode: str) -> dict[str, Any]:
    stable, loss = rows["public-to-public"], rows["public-to-private"]
    if (
        stable["lost"]
        or not loss["lost"]
        or stable["matches"][0] != stable["matches"][1]
        or loss["matches"][0] <= loss["matches"][1]
    ):
        raise ValueError(f"{mode}: old-client catch classification disagrees")
    if mode == exceptions.EXPORTED_CATCH:
        if stable["l0"] == "BREAKING" or loss["l0"] != "BREAKING":
            raise ValueError(f"{mode}: missing exported RTTI evidence")
    elif (
        stable["l2"] != "NO_CHANGE"
        or loss["l0"] == "BREAKING"
        or loss["l2"] != "API_BREAK"
    ):
        raise ValueError(f"{mode}: missing declared base-access evidence")
    return _pair(rows, "public-to-public", "public-to-private")


def _diamond(
    receipts: Path, name: str, baseline: str, replacement: str, verdict: str
) -> dict[str, Any]:
    evidence = {}
    for compiler, report in _compilers(receipts, f"exception-{name}").items():
        frontend = "castxml" if compiler == "g++" else "clang"
        if report["frontend"] != frontend:
            raise ValueError(f"{name}/{compiler}: unexpected header frontend")
        if not report["binary_controls"] or set(report["binary_controls"].values()) != {
            "UNCONFIRMED"
        }:
            raise ValueError(f"{name}/{compiler}: expected unconfirmed ELF comparisons")
        rows: dict[str, Any] = report[
            "runtime_representatives" if name == "diamond-full-runtime" else "rows"
        ]
        stable, broken = f"{baseline}:{baseline}", f"{baseline}:{replacement}"
        control, loss = rows[stable], rows[broken]
        checked = {}
        for name_of_pair, row in ((stable, control), (broken, loss)):
            if "verdict" in row:
                checked[name_of_pair] = row
            else:
                representative = row["diagnostic_representative"]
                if row["native"] != rows[representative]["native"]:
                    raise ValueError(
                        f"{name}/{compiler}: diagnostic representative changed native outcomes"
                    )
                checked[name_of_pair] = report["stored_diagnostics"][representative]
        before = control["native"]
        after = loss["native"]
        diagnosis = checked[broken]
        if (
            before[:2] != before[2:]
            or after[0] <= after[2]
            or loss.get("handler_lost", True) is not True
            or control.get("handler_lost", False) is not False
            or (checked[stable]["verdict"], checked[broken]["verdict"])
            != ("NO_CHANGE", verdict)
            or not any(
                values
                for key, values in diagnosis.items()
                if key == "diagnostics" or key.endswith("_findings")
            )
        ):
            raise ValueError(
                f"{name}/{compiler}: incompatible catch outcome or L2 result disagrees"
            )
        evidence[compiler] = {
            **_pair(rows, stable, broken),
            "l2": checked,
            "frontend": frontend,
        }
        if name == "diamond-full-runtime":
            boundary = report["diagnostic_boundary"]
            trace = boundary["native"]
            if (
                trace[:2] != trace[2:]
                or boundary["verdict"] != "API_BREAK"
                or not boundary["diagnostics"]
            ):
                raise ValueError(
                    f"{name}/{compiler}: narrowing control did not preserve the old handler"
                )
            evidence[compiler]["runtime_preserving_narrowing"] = boundary
    return evidence


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    result = {}

    def record(name: str, floor: str, evidence: dict[str, Any]) -> None:
        if floors.get(name) != floor:
            raise ValueError(f"{name}: expected {floor} in the Lean inventory")
        result[name] = {"lean_floor": floor, "evidence": evidence}

    for mode, floor in (
        (casts.EXPORTED, "L0"),
        (casts.DECLARED, "L2"),
        (casts.HIDDEN, "frozen-client"),
    ):
        record(mode, floor, _cast(_single(receipts, f"cast-{mode}"), mode))
    cleanup = _single(receipts, "exception-cleanup")
    record(
        exceptions.WITNESSES[0],
        "frozen-client",
        _cleanup(cleanup, "fallback-during-unwind", 0),
    )
    record(
        exceptions.WITNESSES[1],
        "frozen-client",
        _cleanup(cleanup, "typed-before-throw", 1),
    )
    for name, (matrix, control, changed) in zip(
        exceptions.WITNESSES[2:], _MATRICES, strict=True
    ):
        record(
            name, "frozen-client", _hidden_matrix(receipts, matrix, control, changed)
        )
    for mode, floor in (
        (exceptions.EXPORTED_CATCH, "L0"),
        (exceptions.DECLARED_CATCH, "L2"),
    ):
        record(mode, floor, _base(_single(receipts, mode), mode))
    for name, suite, control, replacement, verdict in _DIAMONDS:
        record(name, "L2", _diamond(receipts, suite, control, replacement, verdict))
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
