# SPDX-License-Identifier: Apache-2.0
"""Inventory native GCC and Clang option effects without a Cartesian rebuild."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.compiler_inventory import OptionInventory, option_inventory
from abiforge.model.option_mechanisms import classify
from abiforge.model.upgrade_inventory import PROBES, Probe, effect
from abiforge.run.compiler_option_coverage import _HISTORICAL, _historical_observations
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import release_sections
from abiforge.run.machine_abi_options import replay as machine_replay
from abiforge.run.single_factors import run

_COMMON = ("-std=c++17", "-O2", "-g0", "-fPIC", "-shared", "-s")


def _archive(identity: OptionInventory, directory: Path) -> dict[str, Any]:
    """Preserve actual historical outcomes, including refusals and DWARF fallbacks."""
    compiler, target = identity["compiler"], identity["target"]
    variants = _historical_observations(directory, compiler, target)
    if not variants:
        return {"matched": False, "observations": []}
    by_flag = {flag: spelling for spelling, flags in variants.items() for flag in flags}
    observations = []
    with (directory / "observations.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            if (row["compiler"], row["target"], row["campaign"]) != (
                compiler,
                target,
                "option_trials",
            ) or row["case"] == "(baseline)":
                continue
            if row["client_observation"] == "unsupported":
                evidence = "unsupported"
            elif row["checker_verdict"] not in ("", "UNAVAILABLE"):
                evidence = "headers-with-flags"
            elif row["dwarf_fallback_verdict"] not in ("", "UNAVAILABLE"):
                evidence = "dwarf-fallback"
            else:
                evidence = "client-only"
            observations.append(
                {
                    "flag": row["case"],
                    "spelling": by_flag.get(row["case"]),
                    "evidence": evidence,
                    **{
                        k: row[k]
                        for k in (
                            "standards",
                            "backend",
                            "client_observation",
                            "checker_verdict",
                            "dwarf_fallback_verdict",
                            "finding_kinds",
                        )
                    },
                }
            )
    return {"matched": True, "observations": observations}


def _read(library: Path, probe: Probe) -> int | bool:
    release_sections(run(["readelf", "-SW", library], library.parent).stdout)
    symbols = dynamic_symbols(library, "--defined-only")
    if probe.export:
        return probe.export in symbols
    kind, _, size = symbols["sample"]
    if kind not in {"B", "D"}:
        raise ValueError(f"{probe.name}: unexpected sample symbol type {kind}")
    return int(size, 16)


def _probe(
    work: Path, compiler: str, probe: Probe, options: dict[str, list[str]]
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "spelling": next((key for key in probe.spellings if key in options), None),
        "old_flags": probe.old,
        "new_flags": probe.new,
        "observable": f"export:{probe.export}" if probe.export else "bytes:sample",
    }
    library = work / "libsample.so"
    for side, flags in (("old", probe.old), ("new", probe.new)):
        result = run(
            [compiler, *_COMMON, *flags, "-x", "c++", "-", "-o", library],
            work,
            probe.source,
            check=side == "old",
        )
        if result.returncode:
            return {
                **row,
                "result": "build-failed",
                "diagnostic": result.stderr.strip()[:500],
            }
        row[side] = _read(library, probe)
    row["result"] = effect(probe, row["old"], row["new"])
    return row


def _inventory(
    compiler: str, work: Path, machine: dict[str, Any] | None
) -> dict[str, Any]:
    identity = option_inventory(compiler, include_c=True)
    if (
        not identity["target"].startswith("x86_64-")
        or "linux" not in identity["target"]
    ):
        raise ValueError(f"expected Linux x86-64, got {identity['target']}")
    options = identity["options"]
    archive = _archive(identity, _HISTORICAL)
    rows = {probe.name: _probe(work, compiler, probe, options) for probe in PROBES}

    # A spelling is counted only once even when several macro arguments are tried.
    # Failed compilations are attempts, never ABI-effect measurements.
    fresh = {r["spelling"] for r in rows.values() if r["result"] != "build-failed"}
    if machine:
        if (
            machine["compiler"] != identity["compiler"]
            or machine["target"] != identity["target"]
        ):
            raise ValueError("calling convention replay does not match this compiler")
        fresh.update(("-mabi=", "-maccumulate-outgoing-args"))
    archived = {
        r["spelling"] for r in archive["observations"] if r["evidence"] != "unsupported"
    }
    measured = options.keys() & (fresh | archived)
    mechanisms = classify(options, measured)
    return {
        "compiler": identity["compiler"],
        "target": identity["target"],
        "counts": {
            "advertised_spellings": len(options),
            "fresh_measured_spellings": len(options.keys() & fresh),
            "archive_measured_spellings": len(options.keys() & archived),
            "measured_spellings_union": len(measured),
            "unmeasured_spellings": len(options) - len(measured),
            "candidate_spellings": mechanisms["basis"].get("candidate", 0),
            "pending_candidates": len(mechanisms["pending_candidates"]),
            "unclassified_spellings": mechanisms["basis"].get("unknown", 0),
            "probe_results": dict(Counter(r["result"] for r in rows.values())),
        },
        "mechanisms": mechanisms,
        "elf_probes": rows,
        "single_factors_archive": archive,
        "measured_spellings": sorted(measured),
        "unmeasured_spellings": sorted(options.keys() - measured),
    }


def replay(work: Path, *, backend: str | None = None) -> dict[str, Any]:
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "exports.map").write_text("{ global: keep; local: *; };\n")
    machine = machine_replay(work / "machine", compact=True)
    report: dict[str, Any] = {
        "scope": {
            "spellings": "Current driver help. Measured means at least one value in these campaigns only.",
            "elf_probes": "One dynamic symbol per stripped library. No client or checker verdict.",
            "single_factors_archive": "Historical C++ observations with matching banner and target. Headers use build flags.",
            "gcc_calling_convention": "Frozen C17 caller and checker on stripped ELF alone and with compile commands.",
            "mechanisms": "Review hypotheses per help spelling. Value measurements do not prove interactions or safety.",
            "strict_linux_l2": "unmeasured",
        },
        "common_elf_flags": _COMMON,
        "gcc_calling_convention": machine,
        "drivers": {
            cc: _inventory(cc, work, machine if cc == "g++" else None)
            for cc in ("g++", "clang++")
        },
    }
    if backend is not None:
        from abiforge.run.option_replay import replay as replay_l2

        report["l2"] = replay_l2(work / "l2", backend)
        report["scope"]["strict_linux_l2"] = (
            "enum-packing, dual-visibility, private-string"
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--backend",
        choices=("castxml", "clang"),
        help="Add stripped L2 interaction checks with frozen C and C++ clients",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = replay(Path(temp), backend=args.backend)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if "l2" in report:
        print(args.backend, report["l2"]["counts"])
    print(
        json.dumps(
            {cc: row["counts"] for cc, row in report["drivers"].items()}, indent=2
        )
    )


if __name__ == "__main__":
    main()
