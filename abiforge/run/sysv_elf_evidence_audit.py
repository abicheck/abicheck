# SPDX-License-Identifier: Apache-2.0
"""Check ELF binding and TLS evidence against the Lean inventory."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abiforge.run.c_contract_evidence_audit import read_inventory


@dataclass(frozen=True)
class Witness:
    name: str
    suite: str
    floor: str
    control: str
    replacement: str
    native: tuple[str | int, ...]
    diagnostic: str | None = None


_SYMBOL_BASE = "dual-default-1-to-dual-default-1"
_STORAGE_BASE = "tls-64-64"
_VERSION_BASE = "released-default"
_WITNESSES = (
    Witness(
        "cxx-elf-default-version-switch",
        "symbol-versions",
        "L0",
        _SYMBOL_BASE,
        "dual-default-1-to-dual-default-2",
        ("default",),
        "symbol_version_alias_changed",
    ),
    Witness(
        "cxx-elf-alias-retirement",
        "symbol-versions",
        "L0",
        _SYMBOL_BASE,
        "dual-default-1-to-only-1-retained-node",
        ("linked", 1),
        "symbol_moved_version_node",
    ),
    Witness(
        "cxx-elf-node-retirement",
        "symbol-versions",
        "L0",
        _SYMBOL_BASE,
        "dual-default-1-to-only-1-removed-node",
        ("linked", 1),
        "symbol_version_node_removed",
    ),
    Witness(
        "elf-tls-storage-kind",
        "storage",
        "L0",
        _STORAGE_BASE,
        "object-64-64",
        ("old_client", 0),
        "symbol_type_changed",
    ),
    Witness(
        "elf-tls-symbol-size",
        "storage",
        "L0",
        _STORAGE_BASE,
        "tls-32-64",
        ("old_client", 1),
        "tls_var_size_changed",
    ),
    Witness(
        "elf-tls-object-alignment",
        "storage",
        "L2",
        _STORAGE_BASE,
        "tls-64-16",
        ("old_client", 2),
        "var_alignment_changed",
    ),
    Witness(
        "hidden-tls-initial-value",
        "lifecycle",
        "frozen-client",
        "17-deliver",
        "29-deliver",
        ("observations", 0),
    ),
    Witness(
        "hidden-tls-thread-exit-callback",
        "lifecycle",
        "frozen-client",
        "17-deliver",
        "17-omit",
        ("observations", 1),
    ),
    Witness(
        "elf-tls-initializer-required-binding",
        "hook",
        "L0",
        "dynamic-hook",
        "dynamic-no-hook",
        ("required", "exit"),
        "func_removed_elf_only",
    ),
    Witness(
        "tls-initializer-weak-first-access",
        "hook",
        "frozen-client",
        "constant-no-hook",
        "dynamic-no-hook",
        ("weak",),
    ),
    Witness(
        "elf-tls-hook-version-binding",
        "hook-versions",
        "L0",
        _VERSION_BASE,
        "legacy-binding-removed",
        ("required", "exit"),
        "symbol_moved_version_node",
    ),
    Witness(
        "elf-tls-hook-version-node",
        "hook-versions",
        "L0",
        _VERSION_BASE,
        "legacy-node-removed",
        ("required", "exit"),
        "symbol_version_node_removed",
    ),
    Witness(
        "elf-tls-weak-version-need-gate",
        "weak-need",
        "L0",
        _VERSION_BASE,
        "legacy-node-removed",
        ("clients", "hard-need-weak-import", "trace"),
        "symbol_version_node_removed",
    ),
    Witness(
        "elf-tls-weak-version-need-lifecycle",
        "weak-need",
        "frozen-client",
        _VERSION_BASE,
        "legacy-without-registration",
        ("clients", "weak-need-weak-import", "trace"),
    ),
    Witness(
        "elf-tls-symbolic-interposition",
        "interposition",
        "L0",
        "default-functions",
        "default-symbolic",
        ("native", "left"),
        "symbolic_binding_mode_changed",
    ),
)


def _load(receipts: Path, suite: str, compiler: str) -> dict[str, Any]:
    name = f"elf-{suite}-{compiler}.json"
    matches = sorted(receipts.rglob(name))
    if len(matches) != 1:
        raise ValueError(f"expected exactly one {name} receipt, found {len(matches)}")
    report: dict[str, Any] = json.loads(matches[0].read_text(encoding="utf-8"))
    return report


def _at(case: dict[str, Any], path: tuple[str | int, ...]) -> Any:
    value: Any = case
    for part in path:
        value = value[part]
    return value


def _diagnostics(case: dict[str, Any], witness: Witness) -> list[dict[str, Any]]:
    path: tuple[str, ...]
    if witness.suite == "symbol-versions":
        path = ("diagnostics",)
    elif witness.suite == "interposition":
        path = ("L0", "right", "diagnostics")
    else:
        path = (witness.floor, "diagnostics")
    result: list[dict[str, Any]] = _at(case, path)
    return result


def _observe(report: dict[str, Any], witness: Witness) -> dict[str, Any]:
    cases = report if witness.suite == "symbol-versions" else report["rows"]
    control, replacement = cases[witness.control], cases[witness.replacement]
    before = _at(control, witness.native)
    after = _at(replacement, witness.native)
    if before == after:
        raise ValueError(
            f"{witness.name}: the loader or old client did not distinguish the pair"
        )
    if witness.name == "cxx-elf-default-version-switch" and (
        control["linked"] != replacement["linked"]
    ):
        raise ValueError(f"{witness.name}: an explicitly versioned binding changed")
    if witness.diagnostic is not None:
        baseline, changed = (
            _diagnostics(case, witness) for case in (control, replacement)
        )
        if witness.diagnostic in {
            f["kind"] for f in baseline
        } or witness.diagnostic not in {f["kind"] for f in changed}:
            raise ValueError(f"{witness.name}: unexpected evidence at {witness.floor}")
    else:
        levels = ("L0", "L2") if witness.suite == "weak-need" else ("L0", "L2", "L4+L5")
        for level in levels:
            # The build paths in full diagnostic records can vary between providers.
            one, two = (case[level] for case in (control, replacement))
            if one["verdict"] != two["verdict"] or [
                (f["kind"], f["symbol"], f["description"]) for f in one["diagnostics"]
            ] != [
                (f["kind"], f["symbol"], f["description"]) for f in two["diagnostics"]
            ]:
                raise ValueError(f"{witness.name}: the static {level} evidence differs")

    result = {
        "control": {
            "profile": witness.control,
            "observation": before,
            "receipt": control,
        },
        "incompatible": {
            "profile": witness.replacement,
            "observation": after,
            "receipt": replacement,
        },
    }
    if witness.floor == "L2":
        placement = report["placement_control"]
        if control["L0"]["verdict"] != replacement["L0"]["verdict"] or (
            placement["L0"] != replacement["L0"]
            or placement["L2"]["verdict"] != "NO_CHANGE"
            or placement["L2"]["diagnostics"]
        ):
            raise ValueError(f"{witness.name}: L0/L2 placement control disagrees")
        result["placement_control"] = placement
    return result


def audit(inventory: Path, receipts: Path) -> dict[str, Any]:
    floors = read_inventory(inventory)
    reports = {}
    rows = {}
    for witness in _WITNESSES:
        floor = floors.get(witness.name)
        if floor != witness.floor:
            raise ValueError(
                f"{witness.name}: Lean floor {floor!r} differs from {witness.floor}"
            )
        compilers = (
            ("g++",) if witness.suite == "symbol-versions" else ("g++", "clang++")
        )
        evidence = {}
        for compiler in compilers:
            key = (witness.suite, compiler)
            if key not in reports:
                reports[key] = _load(receipts, *key)
            evidence[compiler] = _observe(reports[key], witness)
        rows[witness.name] = {
            "lean_floor": floor,
            "native_observation": witness.native,
            "diagnostic_kind": witness.diagnostic,
            "compilers": evidence,
        }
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
