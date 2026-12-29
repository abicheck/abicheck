# SPDX-License-Identifier: Apache-2.0
"""Check SysV construction, destruction and secondary dispatch evidence floors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model import (
    sysv_cxx_covariant_vbase as covariant,
    sysv_cxx_destructors as primary,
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
        if (
            control["l2"] != "NO_CHANGE"
            or control["assurance"] != "partial"
            or control["findings"]
            or changed["l2"] != "COMPATIBLE_WITH_RISK"
            or changed["assurance"] != "complete"
            or changed["declined"]
            or [row["kind"] for row in changed["findings"]]
            != ["secondary_destructor_entry_effect_changed"]
        ):
            raise ValueError(
                f"{compiler}/{edit}: unexpected destructor entry-effect evidence"
            )
        offsets = [
            i
            for i, (before, after) in enumerate(
                zip(control["native"], changed["native"], strict=True)
            )
            if before != after
        ]
        if offsets != [slot]:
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
            verified = pair == "01"
            declined = changed and not verified
            kinds = [finding["kind"] for finding in case["findings"]]
            if (
                case["l2"] != ("BREAKING" if verified else "NO_CHANGE")
                or case["assurance"] != ("partial" if declined else "complete")
                or bool(case["declined"]) != declined
                or kinds != (["vtable_thunk_offset_changed"] if verified else [])
                or (trace[:mid] != trace[mid:]) != changed
            ):
                raise ValueError(f"{compiler}/{pair}: unexpected vcall replay evidence")
        report[compiler] = indexed
    return report


def _covariant_pair(
    control: dict[str, Any],
    change: dict[str, Any],
    table: str,
    changed_result: int,
    *,
    verified: bool = False,
) -> dict[str, Any]:
    kinds = [finding["kind"] for finding in change["findings"]]
    if (
        (control["assurance"], change["assurance"])
        != ("complete", "complete" if verified else "partial")
        or control["declined"]
        or control["findings"]
        or kinds != (["vtable_thunk_offset_changed"] if verified else [])
        or set(change["declined"]) != (set() if verified else {table})
        or control["trace"] != [101, 1, 101, 1]
        or change["trace"] != [101, 1, changed_result, 1]
    ):
        raise ValueError(f"{table}: unexpected covariant call or L2 assurance")
    return {"control": control, "replacement": change}


def _covariant_evidence(receipts: Path) -> dict[str, Any]:
    suites = {
        title: _load(receipts, f"local-covariant-{title}")
        for title in (
            "receiver",
            "result",
            "result-rtti",
            "base-rtti",
            "both-rtti",
            "leaf-rtti",
            "local-leaf-name",
            "si-rtti",
            "vmi-rtti",
            "table-rtti",
        )
    }
    named = _load(receipts, "covariant-vbase")
    result: dict[str, Any] = {}
    for name, replacement, table, value in (
        (covariant.WITNESS, "01", "_ZTV6Result", 202),
        (covariant.RECEIVER_WITNESS, "10", "_ZTV7Factory", 301),
    ):
        result[name] = {}
        for compiler in ("g++", "clang++"):
            rows = {tuple(row["pair"]): row for row in named[compiler]["basis"]}
            result[name][compiler] = _covariant_pair(
                rows["00", "00"],
                rows["00", replacement],
                table,
                value,
                verified=True,
            )

    for name, variants in (
        (covariant.LOCAL_RECEIVER_WITNESS, ("receiver",)),
        (covariant.LOCAL_RESULT_WITNESS, ("result",)),
        (covariant.LOCAL_RESULT_RTTI_WITNESS, ("result-rtti",)),
        (covariant.LOCAL_BASE_RTTI_WITNESS, ("base-rtti", "both-rtti")),
        (covariant.LOCAL_LEAF_RTTI_WITNESS, ("leaf-rtti", "local-leaf-name")),
        (covariant.LOCAL_NONLEAF_RTTI_WITNESS, ("si-rtti", "vmi-rtti")),
        (covariant.LOCAL_TABLE_RTTI_WITNESS, ("table-rtti",)),
    ):
        table, value = (
            ("_ZTV7Factory", 301) if variants == ("receiver",) else ("_ZTV6Result", 202)
        )
        result[name] = {}
        for variant in variants:
            result[name][variant] = {}
            for compiler in ("g++", "clang++"):
                local_rows = {
                    row["pair"]: row for row in suites[variant][compiler]["basis"]
                }
                result[name][variant][compiler] = _covariant_pair(
                    local_rows["00"],
                    local_rows["01"],
                    table,
                    value,
                    verified=True,
                )

    for name, variant, key, reason in (
        (
            covariant.UNANCHORED_RESULT_WITNESS,
            "table-rtti",
            "unanchored_result",
            "result primary vtable could not be matched",
        ),
        (
            covariant.UNNAMED_THUNK_WITNESS,
            "result",
            "unnamed_thunk",
            "has no matched covariant thunk",
        ),
    ):
        result[name] = {}
        for compiler in ("g++", "clang++"):
            control, change = suites[variant][compiler][key]
            if (
                (control["mode"], change["mode"]) != ("same", "changed")
                or control["trace"] != [101, 1, 101, 1]
                or change["trace"] != [101, 1, 202, 1]
                or control["reason"] != change["reason"]
                or reason not in change["reason"]
            ):
                raise ValueError(
                    f"{name}: expected the same refusal and different native outcomes"
                )
            result[name][compiler] = {"control": control, "replacement": change}
    return result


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
    rows = _load(receipts, "primary-destructor")
    stable = rows["visibility"]["7"]
    for slot, (name, symbol) in enumerate(
        zip(primary.EXPORT_WITNESSES, primary.SYMBOLS, strict=True)
    ):
        new = rows["visibility"][str(7 ^ (1 << slot))]
        expected_codes = [0, 0, 0]
        expected_codes[slot] = 127
        removed = {
            item["symbol"]
            for item in new["diagnostics"]
            if item["kind"] == "func_removed_elf_only"
        }
        if (
            stable["l0"] != "UNCONFIRMED"
            or stable["diagnostics"]
            or stable["linked_clients"] != [0, 0, 0]
            or new["l0"] != "BREAKING"
            or new["linked_clients"] != expected_codes
            or new["virtual_lifetime"] != stable["virtual_lifetime"]
            or removed != {symbol}
        ):
            raise ValueError(f"{name}: expected an isolated destructor export failure")
        add(name, "L0", {"symbol": symbol, "control": stable, "replacement": new})

    control = "cleanup-immediate"
    stable = rows["hidden"][control]
    for slot, (name, edit) in enumerate(
        zip(
            primary.HIDDEN_WITNESSES,
            ("omitted-immediate", "cleanup-deferred"),
            strict=True,
        )
    ):
        new = rows["hidden"][edit]
        changed = [
            i
            for i, (old_trace, new_trace) in enumerate(
                zip(stable["compact"], new["compact"], strict=True)
            )
            if old_trace != new_trace
        ]
        if (
            changed != [slot]
            or rows["hidden_pairs"][f"{control}:{control}"]
            or not rows["hidden_pairs"][f"{control}:{edit}"]
            or any(
                (row["l0"], row["l2"], row["l4_l5"])
                != ("UNCONFIRMED", "NO_CHANGE", "NO_CHANGE")
                for row in (stable, new)
            )
        ):
            raise ValueError(f"{name}: expected an isolated frozen-client trace change")
        add(
            name,
            "frozen-client",
            {
                "client_sha256": rows["client_sha256"],
                "control": stable,
                "replacement": new,
            },
        )
    for name, evidence in _covariant_evidence(receipts).items():
        add(name, "frozen-client", evidence)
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
