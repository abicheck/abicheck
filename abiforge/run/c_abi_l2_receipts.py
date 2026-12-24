# SPDX-License-Identifier: Apache-2.0
"""Validate and index the C ABI L2 receipts produced by the CI matrix."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model.c_abi_l2_inventory import (
    BOUNDARY_WITNESSES,
    OBLIGATIONS,
    SOURCE_REFERENCES,
)
from abiforge.run.c_abi_l2 import FAMILIES, case_expectation, frontend_families
from abiforge.run.c_abi_l2_native import compiler_options, language_standard
from abiforge.run.c_abi_l2_policy import verify_preserved

_LIVE_SIDES = {
    "report.json": frozenset(),
    "report-live.json": frozenset({"old", "new"}),
    "report-live-old.json": frozenset({"old"}),
    "report-live-new.json": frozenset({"new"}),
}
_DEPENDENCY_MEMBERS = ("codec", "bias")


@dataclass(frozen=True, slots=True)
class _HeaderProfile:
    frontend: str
    standard: str
    old_options: tuple[str, ...] = ()
    new_options: tuple[str, ...] = ()


def _has_independent_witness(case: dict[str, Any]) -> bool:
    return (
        type(case.get("client_exit")) is int
        or bool(case.get("llvm_definition") or case.get("assembly"))
        or all(case.get(name) for name in ("client_convention", "provider_convention"))
    )


def _operands_match(
    report: dict[str, Any], profile: _HeaderProfile, live_sides: frozenset[str]
) -> bool:
    provenance = report.get("input_provenance", {})
    actual_frontend = (
        "gcc-experimental" if profile.frontend == "gcc" else profile.frontend
    )
    for side, options in (("old", profile.old_options), ("new", profile.new_options)):
        source = provenance.get(side, {})
        toolchain = source.get("toolchain", {})
        target = toolchain.get("target_triple_effective", "").split("-")
        live = side in live_sides
        dump_frontend = (source.get("dump") or {}).get("frontend")
        recorded_options = iter(source.get("compiler_arguments") or ())
        if (
            source.get("frontend") != actual_frontend
            or source.get("from_headers") is not True
            or source.get("standard") != profile.standard
            or not all(flag in recorded_options for flag in options)
            or source.get("revision_label") != (side if live else "unknown")
            or dump_frontend != (None if live else actual_frontend)
            or toolchain.get("resolved_lang_mode") != "c"
            or toolchain.get("target_pointer_width") != "64"
            or toolchain.get("target_endianness") != "little"
            or target[0] != "x86_64"
            or "linux" not in target
        ):
            return False
    return True


def _validate_report(
    root: Path,
    path: Path,
    expected: str,
    findings: set[tuple[str, str]],
    profile: _HeaderProfile,
    live_sides: frozenset[str],
) -> dict[str, str]:
    raw = path.read_bytes()
    report = json.loads(raw)
    observed = {(row["kind"], row["symbol"]) for row in report["changes"]}
    if (
        expected != report["verdict"]
        or report.get("exit", {}).get("code")
        != {"BREAKING": 4, "API_BREAK": 2}.get(expected, 0)
        or findings != observed
        or not report_has_l2_header_evidence(report)
        or not _operands_match(report, profile, live_sides)
    ):
        raise ValueError(f"{path}: comparison report differs from its L2 receipt")
    return {
        "report": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _dependency_reports(
    root: Path, folder: Path, case: dict[str, Any], frontend: str, variant: str
) -> list[dict[str, str]]:
    members = case.get("dependency_members", {})
    if set(members) != {f"lib{name}.so" for name in _DEPENDENCY_MEMBERS}:
        raise ValueError(f"{folder}: missing public dependency comparisons")
    reports = []
    profile = _HeaderProfile(frontend, language_standard("dependency_record"))
    for name in _DEPENDENCY_MEMBERS:
        findings = {tuple(row) for row in members[f"lib{name}.so"]}
        breaking = variant == "field_order" and name == "codec"
        required = {("type_field_offset_changed", "Packet")} if breaking else set()
        if required - findings or (not required and findings):
            raise ValueError(
                f"{folder}: unexpected public dependency findings for {name}"
            )
        expect = "BREAKING" if breaking else "NO_CHANGE"
        for filename in ("report.json", "report-live.json"):
            reports.append(
                _validate_report(
                    root,
                    folder / f"{name}-{filename}",
                    expect,
                    findings,
                    profile,
                    _LIVE_SIDES[filename],
                )
            )
    return reports


def comparison_reports(
    root: Path, directory: Path, family: str, cases: dict[str, Any], *, frontend: str
) -> list[dict[str, str]]:
    """Index the stored and live JSON evidence for every candidate comparison."""
    reports = []
    for variant in ("old", *FAMILIES[family]):
        folder = directory / family / variant
        case = cases[f"{family}/{variant}"]
        if case.get("language_standard") != language_standard(
            family
        ) or not _has_independent_witness(case):
            raise ValueError(f"{folder}: missing independent C ABI evidence")
        if variant == "old":
            continue
        expected, required = case_expectation(family, variant)
        findings = {tuple(row) for row in case["findings"]}
        if (
            case["verdict"] != expected
            or required - findings
            or (not required and findings)
        ):
            raise ValueError(f"{folder}: unexpected comparison receipt")
        old_options = compiler_options(family, "old")
        new_options = compiler_options(family, variant)
        profile = _HeaderProfile(
            frontend, language_standard(family), old_options, new_options
        )
        live_reports = (
            ("report-live-old.json", "report-live-new.json")
            if new_options != old_options
            else ("report-live.json",)
        )
        for name in ("report.json", *live_reports):
            reports.append(
                _validate_report(
                    root, folder / name, expected, findings, profile, _LIVE_SIDES[name]
                )
            )
        if family == "preserved_signature_edits" and variant == "break":
            if case.get("signature_verdicts") != verify_preserved(folder, case):
                raise ValueError(f"{folder}: inconsistent ADR-094 verdicts")
        if family == "dependency_record":
            reports.extend(_dependency_reports(root, folder, case, frontend, variant))
    return reports


def family_obligations() -> dict[str, str]:
    mapped = {}
    for name, obligation in OBLIGATIONS.items():
        for family in obligation.families:
            if family in mapped:
                raise ValueError(f"multiple C ABI obligations for {family}")
            mapped[family] = name
    if unmatched := FAMILIES.keys() ^ mapped.keys():
        raise ValueError(
            f"families missing a generator or obligation: {sorted(unmatched)}"
        )
    for question, witnesses in BOUNDARY_WITNESSES.items():
        if (
            not witnesses
            or not set(witnesses) <= mapped.keys()
            or len({mapped[family] for family in witnesses}) != 1
        ):
            raise ValueError(f"invalid C ABI witness group for {question}")
    return mapped


def summarize_receipts(root: Path, *, sparse: bool = False) -> dict[str, object]:
    """Validate every receipt; a sparse run needs each family on one frontend."""
    obligation_for = family_obligations()
    expected = {
        (frontend, family)
        for frontend in ("clang", "castxml", "gcc")
        for family in frontend_families(frontend)
    }
    seen: dict[tuple[str, str], dict[str, object]] = {}
    for path in sorted(root.rglob("receipt.json")):
        raw = path.read_bytes()
        receipt = json.loads(raw)
        frontend = receipt["frontend"]
        families = receipt["inventory"]["tested_families"]
        if (
            receipt["target"] != "linux-x86_64"
            or receipt.get("abi") != "sysv-amd64-lp64"
            or not receipt.get("libc", "").startswith("glibc ")
            or len(families) != 1
        ):
            raise ValueError(
                f"{path}: a CI receipt must cover one native Linux x86-64 family"
            )
        (family,) = families
        pair = (frontend, family)
        if pair not in expected or pair in seen:
            raise ValueError(
                f"{path}: unexpected or duplicate receipt for {frontend}/{family}"
            )
        variants = ("old", *FAMILIES[family])
        cases = receipt["cases"]
        if set(cases) != {f"{family}/{variant}" for variant in variants}:
            raise ValueError(f"{path}: incomplete {frontend}/{family} comparisons")
        seen[pair] = {
            "frontend": frontend,
            "family": family,
            "obligation": obligation_for[family],
            "language_standard": language_standard(family),
            "variant_verdicts": {
                variant: cases[f"{family}/{variant}"]["verdict"]
                for variant in FAMILIES[family]
            },
            "comparisons": len(variants) - 1,
            "libc": receipt["libc"],
            "receipt": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "reports": comparison_reports(
                root, path.parent, family, cases, frontend=frontend
            ),
        }
    missing = expected - seen.keys()
    if sparse:
        covered = {family for _, family in seen}
        blocking = {pair for pair in missing if pair[1] not in covered}
    else:
        blocking = missing
    if blocking:
        names = ", ".join(
            f"{frontend}/{family}" for frontend, family in sorted(blocking)
        )
        raise ValueError(f"missing C ABI receipts: {names}")
    open_obligations = {
        name: list(obligation.pending)
        for name, obligation in OBLIGATIONS.items()
        if obligation.pending
    }
    return {
        "target": "linux-x86_64",
        "abi": "sysv-amd64-lp64",
        "implemented_matrix_complete": not missing,
        "target_profile_complete": not open_obligations and not missing,
        "source_references": SOURCE_REFERENCES,
        "obligations": {
            name: {
                "reference": obligation.reference,
                "sources": list(obligation.sources),
                "families": list(obligation.families),
                "boundary_witnesses": {
                    question: list(families)
                    for question, families in BOUNDARY_WITNESSES.items()
                    if obligation_for[families[0]] == name
                },
                "open_subcases": list(obligation.pending),
            }
            for name, obligation in OBLIGATIONS.items()
        },
        "open_obligations": open_obligations,
        "family_receipts": [seen[pair] for pair in sorted(seen)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("summary", type=Path)
    parser.add_argument(
        "--sparse",
        action="store_true",
        help="accept a run that checked each family on only some frontends",
    )
    args = parser.parse_args()
    args.summary.unlink(missing_ok=True)
    args.summary.write_text(
        json.dumps(summarize_receipts(args.receipts, sparse=args.sparse), indent=2)
        + "\n"
    )


if __name__ == "__main__":
    main()
