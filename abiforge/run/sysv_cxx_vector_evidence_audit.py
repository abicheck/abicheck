# SPDX-License-Identifier: Apache-2.0
"""Bind C++ vector evidence floors to compiler placement, L2 and replay."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model import (
    sysv_cxx_vector512 as v512,
    sysv_cxx_vector_prefix as prefix,
    sysv_cxx_vector_sret as sret,
    sysv_cxx_vector_target_return as target,
    sysv_cxx_wide_vector as wide,
)
from abiforge.run.c_contract_evidence_audit import read_inventory


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    classes: dict[str, Any] = {}
    compiler_only: dict[str, Any] = {}

    def load(suite: str) -> dict[str, Any]:
        matches = list(receipts.rglob(f"sysv-cxx-{suite}-summary.json"))
        if len(matches) != 1:
            raise ValueError(f"{suite}: expected one receipt, found {len(matches)}")
        report: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
        return report

    def record(
        name: str,
        report: dict[str, Any],
        control: str,
        replacement: str,
        placement: tuple[Any, Any],
        finding: str,
        *,
        symbol: str = "measure",
        layer: str = "L2",
    ) -> None:
        if floors.get(name) != "L2" or name in classes or name in compiler_only:
            raise ValueError(f"{name}: expected a unique L2 class from Lean")
        old, new = (report["rows"][case] for case in (control, replacement))
        if layer:
            before, after = old[layer], new[layer]
            if (before["verdict"], after["verdict"]) != ("NO_CHANGE", "BREAKING"):
                raise ValueError(f"{name}: expected compatible control and L2 break")
            signatures = {(d["kind"], d["symbol"]) for d in after["diagnostics"]}
        else:
            before, after = old, new
            signatures = {(d[0], d[1]) for d in after["diagnostics"]}
        if before["diagnostics"] or (finding, symbol) not in signatures:
            raise ValueError(f"{name}: missing class-specific L2 diagnostic")
        if placement[0] == placement[1]:
            raise ValueError(f"{name}: expected distinct compiler placements")
        if report["native_executed"]:
            if (
                not new["native"]
                or len(old["native"]) <= len(new["native"])
                or old["native"][: len(new["native"])] != new["native"]
            ):
                raise ValueError(
                    f"{name}: expected compatible calls and mismatch-safe replay"
                )
        elif old["native"] is not None or new["native"] is not None:
            raise ValueError(f"{name}: native receipt contradicts ISA availability")

        result = classes if report["native_executed"] else compiler_only
        result[name] = {
            "lean_floor": "L2",
            "evidence": {
                "symbol": symbol,
                "placement": placement,
                "control": {"case": control, "receipt": old},
                "replacement": {"case": replacement, "receipt": new},
            },
        }

    calling = "calling_convention_changed"
    report = load("wide-vector")
    for name, key, symbol in zip(
        wide.WITNESSES,
        (
            "direct_registers",
            "result_registers",
            "last_argument_locations",
            "mixed_rollback_locations",
        ),
        ("take_direct", "give_direct", "take_last", "take_mixed_rollback"),
        strict=True,
    ):
        record(
            name,
            report,
            "base-to-base",
            "base-to-avx",
            report["rows"]["base-to-avx"][key],
            calling,
            symbol=symbol,
            layer="L2_with_options",
        )

    for suite, name, before, after, key, finding, symbol in (
        (
            "vector-prefix",
            prefix.WITNESS,
            "padded",
            "mixed",
            "vector",
            calling,
            "measure",
        ),
        (
            "vector-destructor",
            prefix.DESTRUCTOR_WITNESS,
            "padded",
            "destructor",
            "prefix",
            "value_abi_trait_changed",
            "measure",
        ),
        ("vector-sret", sret.WITNESS, "direct", "sret", "vector", calling, "measure"),
    ):
        report = load(suite)
        control, change = f"avx-{before}-to-{before}", f"avx-{before}-to-{after}"
        record(
            name,
            report,
            control,
            change,
            report["rows"][change][key],
            finding,
            symbol=symbol,
        )

    report = load("vector-target-return")
    control, change = "avx-no-avx-to-no-avx", "avx-no-avx-to-avx"
    measured = report["rows"][change]
    arguments = dict(
        zip((p.symbol for p in target.PREFIXES), measured["arguments"], strict=True)
    )
    for name, symbol in (
        (target.WITNESS, "produce"),
        (target.ARGUMENT_WITNESS, "consume"),
        (target.LAST_PAIR_WITNESS, "consume6"),
        (target.PARTIAL_STACK_WITNESS, "consume7"),
        (target.SRET_ROLLBACK_WITNESS, "consume_sret5"),
        (target.PAIR_WITNESS, "consume_pair6"),
        (target.MIXED_ROLLBACK_WITNESS, "consume_mixed6"),
    ):
        placement = measured["carrier"] if symbol == "produce" else arguments[symbol]
        record(name, report, control, change, placement, calling, symbol=symbol)

    report = load("vector512")
    for name, symbol, old, new in (
        (v512.ARGUMENT_WITNESS, "consume", "avx512f-xmm", "avx512f-zmm"),
        (v512.XMM_PRESSURE_WITNESS, "consume5", "avx512f-xmm", "avx512f-zmm"),
        (v512.YMM_PRESSURE_WITNESS, "consume7", "avx512f-ymm", "avx512f-zmm"),
        (v512.MIXED_ROLLBACK_WITNESS, "consume_mixed6", "avx512f-xmm", "avx512f-zmm"),
        (v512.SRET_ROLLBACK_WITNESS, "consume_sret5", "avx512f-xmm", "avx512f-zmm"),
        (v512.RETURN_WITNESS, "produce", "avx512f-xmm", "avx512f-zmm"),
        (v512.TU_ARGUMENT_WITNESS, "consume_default", "avx-xmm", "avx512f-xmm"),
        (
            v512.MIXED_WIDTH_WITNESS,
            "consume_smallfirst_6",
            "avx512f-xmm",
            "avx512f-zmm",
        ),
        (v512.PAIR_WITNESS, "consume_pair6", "avx512f-xmm", "avx512f-zmm"),
        (v512.TU_RETURN_WITNESS, "produce_default", "avx-xmm", "avx512f-xmm"),
    ):
        change = f"{old}-to-{new}"
        row = report["rows"][change]
        index = v512.SYMBOLS.index(symbol)
        placement = (row["before"][index], row["after"][index])
        record(
            name,
            report,
            f"{old}-to-{old}",
            change,
            placement,
            calling,
            symbol=symbol,
            layer="",
        )

    return {
        "inventory_classes": len(floors),
        "classes": classes,
        "compiler_only": compiler_only,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = audit(args.inventory, args.receipts)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
