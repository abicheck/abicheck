# SPDX-License-Identifier: Apache-2.0
"""Audit local-static initialization, binding and loader evidence floors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model.sysv_cxx_guard_sharing import GUARD
from abiforge.model.sysv_cxx_unique_static import SYMBOL
from abiforge.run.c_contract_evidence_audit import read_inventory

HIDDEN = (
    (
        "hidden-static-guard-exception-retry",
        "guard-retry",
        "retry-throws",
        "seal-throws",
        "retry",
        "seal",
    ),
    (
        "hidden-static-guard-concurrent-publication",
        "guard-contention",
        "wait-overlap",
        "bypass-overlap",
        "wait",
        "bypass",
    ),
    (
        "hidden-static-guard-abort-with-waiter",
        "guard-abort-waiter",
        "retry-throws",
        "seal-throws",
        "retry",
        "seal",
    ),
    (
        "hidden-static-guard-repeated-abort-with-waiters",
        "guard-multiple-waiters",
        "retry-2-failures",
        "seal-2-failures",
        "retry",
        "seal",
    ),
    (
        "hidden-static-guard-cross-slot-reentry",
        "guard-reentry",
        "per-slot-peer-0",
        "global-peer-0",
        "per-slot",
        "global",
    ),
)

LOADER = (
    (
        "template-static-namespace-sharing",
        "unique-static",
        "weak-unique-separate",
        "weak-unique-same",
    ),
    (
        "weak-static-guard-load-scope",
        "guard-weak-scope",
        "weak-global-load-left-left-first",
        "weak-local-load-left-left-first",
    ),
    (
        "mixed-static-guard-load-scope",
        "guard-mixed-scope",
        "unique-weak-global-load-left-left-first",
        "unique-weak-local-load-left-left-first",
    ),
    (
        "static-guard-third-provider-preemption",
        "guard-third-scope",
        "guard-no-storage-local-left-first",
        "guard-no-storage-global-left-first",
    ),
    (
        "static-guard-late-third-provider-preemption",
        "guard-load-timing",
        "exposed-global-late-left-first",
        "exposed-global-between-left-first",
    ),
    (
        "static-guard-late-plt-initializer-preemption",
        "guard-lazy-plt",
        "exposed-global-lazy-warm",
        "exposed-global-lazy-cold",
    ),
    (
        "static-guard-versioned-late-plt-preemption",
        "guard-versioned-plt",
        "matching-global-lazy-warm",
        "matching-global-lazy-cold",
    ),
    (
        "static-guard-concurrent-versioned-plt-retry",
        "guard-concurrent-plt",
        "dual-global-now-throws",
        "dual-global-lazy-cold-throws",
    ),
    (
        "static-guard-needed-version-symbol-resolution",
        "guard-needed-version",
        "hole-lazy-after",
        "hole-lazy-none",
    ),
    (
        "static-guard-unversioned-needed-fallback",
        "guard-unversioned-need",
        "plain-lazy-none",
        "empty-other-lazy-none",
    ),
    (
        "static-guard-transitive-version-needs-only-provider",
        "guard-transitive-need",
        "needs-only/retained/lazy",
        "needs-only/hole/lazy",
    ),
    (
        "static-guard-weak-import-with-version-need",
        "guard-weak-need",
        "removed/weak-need-weak-import/rescue",
        "removed/weak-need-weak-import/none",
    ),
    (
        "static-guard-namespace-sharing",
        "guard-sharing",
        "local-separate-left-first",
        "local-same-left-first",
    ),
    (
        "template-static-gnu-unique-lookup-retention",
        "unique-retention",
        "weak-load-only",
        "weak-lookup",
    ),
)

ELF = (
    (
        "template-static-gnu-unique-binding",
        "unique-static",
        "unique-unique-same",
        "weak-unique-same",
        ("providers", "left-unique", "L0"),
        ("providers", "left-weak", "L0"),
        "symbol_binding_lost_unique",
        SYMBOL,
    ),
    (
        "static-guard-gnu-unique-to-weak",
        "guard-weak-scope",
        "unique-local-load-left-left-first",
        "weak-local-load-left-left-first",
        ("providers", "unique", "left", "L0"),
        ("providers", "weak", "left", "L0"),
        "symbol_binding_lost_unique",
        GUARD,
    ),
    (
        "static-guard-needed-version-node-gate",
        "guard-needed-version",
        "retained-lazy-before",
        "removed-lazy-before",
        ("providers", "retained", "L0"),
        ("providers", "removed", "L0"),
        "symbol_version_node_removed",
        "SEED_1",
    ),
    (
        "static-guard-weak-version-need-gate",
        "guard-weak-need",
        "retained/hard-need-weak-import/rescue",
        "removed/hard-need-weak-import/rescue",
        ("providers", "retained", "L0"),
        ("providers", "removed", "L0"),
        "symbol_version_node_removed",
        "SEED_1",
    ),
    (
        "static-guard-export-removal",
        "guard-sharing",
        "unique-same-left-first",
        "local-same-left-first",
        ("providers", "unique", "L0"),
        ("providers", "local", "L0"),
        "var_removed_elf_only",
        GUARD,
    ),
)


def _load(receipts: Path, suite: str, compiler: str) -> dict[str, Any]:
    filename = f"{suite}-{compiler}-summary.json"
    matches = list(receipts.rglob(filename))
    if len(matches) != 1:
        raise ValueError(f"{filename}: expected one receipt, found {len(matches)}")
    report: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
    return report


def _get(report: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
    current = report
    for key in path:
        current = current[key]
    return current


def _signatures(report: dict[str, Any]) -> set[tuple[str, str]]:
    return {(item["kind"], item["symbol"]) for item in report["diagnostics"]}


def _pair(report: dict[str, Any], control: str, change: str) -> dict[str, Any]:
    old, new = (report["rows"][case] for case in (control, change))
    if not old["compatible"] or new["compatible"] or old["trace"] == new["trace"]:
        raise ValueError(
            f"{control}, {change}: expected distinct compatibility outcomes"
        )
    if not report["frozen_sha256"]:
        raise ValueError(f"{change}: missing released executable identity")
    return {
        "frozen_sha256": report["frozen_sha256"],
        "control": {"case": control, "receipt": old},
        "replacement": {"case": change, "receipt": new},
    }


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    classes: dict[str, Any] = {}

    def add(name: str, floor: str, evidence: dict[str, Any]) -> None:
        if floors.get(name) != floor or name in classes:
            raise ValueError(f"{name}: expected a unique {floor} class from Lean")
        classes[name] = {"lean_floor": floor, "evidence": evidence}

    for name, suite, control, change, old_provider, new_provider in HIDDEN:
        evidence = {}
        for compiler in ("g++", "clang++"):
            report = _load(receipts, suite, compiler)
            case = _pair(report, control, change)
            old, new = (
                report["providers"][provider]
                for provider in (old_provider, new_provider)
            )
            for level, verdict in (
                ("L0", "UNCONFIRMED"),
                ("L2", "NO_CHANGE"),
                ("L4+L5", "NO_CHANGE"),
            ):
                if old[level] != new[level] or old[level]["verdict"] != verdict:
                    raise ValueError(
                        f"{name}: public evidence distinguishes the hidden policy"
                    )
            evidence[compiler] = {
                **case,
                "static_control": old,
                "static_replacement": new,
            }
        add(name, "frozen-client", evidence)

    for name, suite, control, change in LOADER:
        evidence = {}
        for compiler in ("g++", "clang++"):
            report = _load(receipts, suite, compiler)
            case = _pair(report, control, change)
            context = {
                key: report[key]
                for key in (
                    "providers",
                    "consumer",
                    "consumers",
                    "fallbacks",
                    "auxiliaries",
                )
                if key in report
            }
            evidence[compiler] = {**case, "static_evidence": context}
        add(name, "frozen-client", evidence)

    for name, suite, control, change, old_path, new_path, kind, symbol in ELF:
        evidence = {}
        for compiler in ("g++", "clang++"):
            report = _load(receipts, suite, compiler)
            case = _pair(report, control, change)
            old, new = _get(report, old_path), _get(report, new_path)
            if (kind, symbol) in _signatures(old) or (kind, symbol) not in _signatures(
                new
            ):
                raise ValueError(f"{name}: missing isolated L0 diagnostic")
            evidence[compiler] = {
                **case,
                "static_control": old,
                "static_replacement": new,
            }
        add(name, "L0", evidence)
    return {"inventory_classes": len(floors), "classes": classes}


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
