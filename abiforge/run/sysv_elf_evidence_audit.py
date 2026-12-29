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
_RUNTIME_WITNESSES = (
    Witness(
        "elf-tls-dlopen-scope-and-promotion",
        "dlopen",
        "frozen-client",
        "late-symbolic",
        "early-symbolic",
        ("replacement",),
    ),
    Witness(
        "elf-tls-dlmopen-namespace-isolation",
        "namespaces",
        "frozen-client",
        "new-isolated/left/default-symbolic",
        "new-shared/left/default-symbolic",
        ("trace",),
    ),
    Witness(
        "hidden-tls-pending-dlclose",
        "dlclose",
        "frozen-client",
        "registered-unloadable",
        "skipped-unloadable",
        ("trace",),
    ),
    Witness(
        "hidden-tls-dlmopen-close-and-reload",
        "namespace-close",
        "frozen-client",
        "new/registered-unloadable/ordinary-open",
        "new/skipped-unloadable/ordinary-open",
        ("trace",),
    ),
    Witness(
        "hidden-tls-two-worker-close-and-reload",
        "two-workers",
        "frozen-client",
        "mask-3-unloadable/first-first",
        "mask-1-unloadable/first-first",
        ("trace",),
    ),
    Witness(
        "elf-tls-nodelete-retention",
        "dlclose",
        "L0",
        "registered-unloadable",
        "registered-nodelete",
        ("trace", 5),
        "dynamic_loading_flags_changed",
    ),
    Witness(
        "hidden-cross-dso-tls-destructor-membership",
        "teardown-order",
        "frozen-client",
        "both-left-first",
        "right-only-left-first",
        ("events",),
    ),
    Witness(
        "hidden-cross-dso-tls-destructor-order",
        "teardown-order",
        "frozen-client",
        "both-left-first",
        "both-right-first",
        ("events",),
    ),
    Witness(
        "hidden-reentrant-tls-destructor-registration",
        "reentrant",
        "frozen-client",
        "spawn-cold",
        "skip-cold",
        ("events",),
    ),
    Witness(
        "hidden-reentrant-tls-destructor-order",
        "reentrant",
        "frozen-client",
        "spawn-cold",
        "spawn-warm",
        ("events",),
    ),
)
_STATIC_LEVELS = {
    "dlopen": ("L0",),
    "namespaces": ("L0",),
    "weak-need": ("L0", "L2"),
}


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


def _static_profile(
    report: dict[str, Any], case: dict[str, Any], suite: str
) -> dict[str, Any]:
    if suite in {"namespace-close", "two-workers"}:
        provider: dict[str, Any] = report["providers"][case["provider"]]
        return provider
    return case


def _static_signature(case: dict[str, Any], level: str) -> tuple[object, ...]:
    report = case[level]
    # Two link-map sides have independent ELF reports. Ordinary reports may
    # contain paths that differ between otherwise equivalent provider builds.
    if "left" in report and "right" in report:
        return tuple(_static_signature(report, side) for side in ("left", "right"))
    return report["verdict"], tuple(
        (item["kind"], item["symbol"], item["description"])
        for item in report["diagnostics"]
    )


def _observe(report: dict[str, Any], witness: Witness) -> dict[str, Any]:
    if witness.suite == "symbol-versions":
        cases = report
    else:
        cases = report["cases" if witness.suite == "dlopen" else "rows"]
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
    if witness.suite == "dlopen":
        if control["changed"] or not replacement["changed"]:
            raise ValueError(
                f"{witness.name}: the promotion control changed compatibility"
            )
    elif witness in _RUNTIME_WITNESSES and (
        not control["compatible"] or replacement["compatible"]
    ):
        raise ValueError(f"{witness.name}: unexpected old-client compatibility")
    if witness.name.endswith("destructor-order") and sorted(before) != sorted(after):
        raise ValueError(f"{witness.name}: reordering changed destructor membership")

    one, two = (
        _static_profile(report, case, witness.suite) for case in (control, replacement)
    )
    compared_levels: tuple[str, ...] = (witness.floor,)
    if witness.diagnostic is not None:
        baseline, changed = (_diagnostics(case, witness) for case in (one, two))
        if witness.diagnostic in {
            f["kind"] for f in baseline
        } or witness.diagnostic not in {f["kind"] for f in changed}:
            raise ValueError(f"{witness.name}: unexpected evidence at {witness.floor}")
        if witness.name == "elf-tls-nodelete-retention" and not any(
            f["kind"] == witness.diagnostic and f["new_value"] == "NODELETE"
            for f in changed
        ):
            raise ValueError(f"{witness.name}: missing NODELETE evidence")
    else:
        compared_levels = _STATIC_LEVELS.get(witness.suite, ("L0", "L2", "L4+L5"))
        if witness.name == "hidden-tls-initial-value":
            compared_levels = ("L0", "L2")
            source = two["L4+L5"]
            findings = source["diagnostics"]
            if (
                one["L4+L5"]["diagnostics"]
                or source["verdict"] != "COMPATIBLE_WITH_RISK"
                or [
                    (f["kind"], f["symbol"], f["old_value"], f["new_value"])
                    for f in findings
                ]
                != [
                    (
                        "source_scalar_history_return_changed",
                        "tls_step",
                        str(before),
                        str(after),
                    )
                ]
            ):
                raise ValueError(
                    f"{witness.name}: missing first per-thread return diagnostic"
                )
        if witness.suite == "reentrant":
            compared_levels = ("L0", "L2")
            source = two["L4+L5"]
            if (
                one["L4+L5"]["diagnostics"]
                or source["verdict"] != "COMPATIBLE_WITH_RISK"
                or [
                    (f["kind"], f["symbol"], f["field_name"])
                    for f in source["diagnostics"]
                ]
                != [
                    (
                        "source_parameter_effect_changed",
                        "prepare",
                        "thread callback schedule",
                    )
                ]
            ):
                raise ValueError(
                    f"{witness.name}: missing thread callback schedule diagnostic"
                )
        for level in compared_levels:
            if _static_signature(one, level) != _static_signature(two, level):
                raise ValueError(f"{witness.name}: the static {level} evidence differs")

    result: dict[str, Any] = {
        "compared_static_levels": compared_levels,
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
    if witness.suite in {"namespace-close", "two-workers"}:
        result["control"]["provider_evidence"] = one
        result["incompatible"]["provider_evidence"] = two
    if "trace_columns" in report:
        result["trace_columns"] = report["trace_columns"]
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
    for witness in (*_WITNESSES, *_RUNTIME_WITNESSES):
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
