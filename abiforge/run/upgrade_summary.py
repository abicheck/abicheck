# SPDX-License-Identifier: Apache-2.0
"""Collect Linux upgrade CI receipts while keeping each denominator separate."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.client_controls import summary
from abiforge.model.l2_checklist import targets
from abiforge.model.upgrade_clients import coverage
from abiforge.model.upgrade_inventory import PROBES
from abiforge.model.upgrade_minimum import check_transfer, profiles
from abiforge.run.option_replay import validate as validate_option_replay
from abiforge.run.upgrade_wheel import validate

_DRIVERS = {"g++", "clang++"}
_LEVELS = {"L0", "L2", "L2+flags", "L3"}


def _flags(report: dict[str, Any]) -> dict[str, Any]:
    if report["mode"] != "full" or report["producers"].keys() != _DRIVERS:
        raise ValueError("need full replays for both producers")
    if report["counts"].keys() != _LEVELS or report["transfer"].keys() != _LEVELS:
        raise ValueError("incomplete evidence levels")
    grid = profiles()
    for level in _LEVELS:
        counts: Counter[str] = Counter()
        stable = True
        for producer in report["producers"].values():
            rows = producer["rows"]
            if rows.keys() != {p.id for p in grid}:
                raise ValueError("incomplete flag replay")
            observations = {}
            for p in grid:
                row = rows[p.id]
                if (
                    tuple(row["layout"]) != p.layout
                    or row["representative"] != p.representative
                ):
                    raise ValueError("unexpected compiler layout or representative")
                scan = row["levels"][level]
                counts[scan["outcome"]] += 1
                observations[p.id] = (row["layout"], row["frozen"], scan)
            try:
                check_transfer(observations)
            except ValueError:
                if level != "L3":
                    raise
                stable = False
        if report["transfer"][level] is not stable or counts != Counter(
            report["counts"][level]
        ):
            raise ValueError(f"incorrect replay summary at {level}")
    return {
        "counts": report["counts"],
        "transfer": report["transfer"],
        "profiles_per_producer": len(grid),
        "representatives_per_producer": sum(p.selected for p in grid),
    }


def _packages(report: dict[str, Any]) -> dict[str, Any]:
    grid = profiles()
    default = grid[0].layout
    controls = {p.id for p in grid if p.layout != default and p.layout[0] == default[0]}
    if report["profile"] != "B+H+pkg-config" or report["producers"].keys() != _DRIVERS:
        raise ValueError("missing package evidence")
    counts: Counter[str] = Counter()
    for data in report["producers"].values():
        check_transfer(data["rows"])
        if data["twins"].keys() != controls or any(
            (t["verdict"], t["exit"], t["claims"], t["outcome"])
            != ("NO_CHANGE", 0, [], "TN")
            for t in data["twins"].values()
        ):
            raise ValueError("missing or noisy compatible twins")
        for p in grid:
            row = data["rows"][p.id]
            changed = p.layout != default
            expected = ("BREAKING", 4, "TP") if changed else ("NO_CHANGE", 0, "TN")
            if (row["verdict"], row["exit"], row["outcome"]) != expected or (
                tuple(row["client"]) != (42, 85, 119)
            ) != changed:
                raise ValueError(f"incorrect package replay for {p.id}")
            counts[row["outcome"]] += 1
    if report["counts"] != counts or report["extra_controls"] != len(controls) * len(
        _DRIVERS
    ):
        raise ValueError("incorrect package totals")
    return {"counts": dict(counts), "extra_controls": report["extra_controls"]}


def collect(directory: Path, backend: str) -> dict[str, Any]:
    def read(name: str) -> dict[str, Any]:
        data = json.loads((directory / name).read_text(encoding="utf-8"))
        if name != "inventory.json" and data["backend"] != backend:
            raise ValueError(f"unexpected backend in {name}")
        return dict(data)

    checklist = read("checklist.json")
    diagnostics = checklist["diagnostics"]
    counts = Counter(row["status"] for row in diagnostics.values())
    if (
        diagnostics.keys() != targets().keys()
        or counts["failed"]
        or counts != checklist["counts"]
    ):
        raise ValueError("incomplete or failed checklist")
    if checklist["experiments"].keys() != {v["case"] for v in diagnostics.values()}:
        raise ValueError("incomplete checklist experiments")
    focused = summary(checklist["experiments"])
    if focused != checklist["focused_clients"] or focused["failed"]:
        raise ValueError("incorrect focused client summary")
    clients = coverage(checklist["experiments"])
    if clients != checklist["client_coverage"] or clients["combined"].get("failed"):
        raise ValueError("incorrect client summary")
    inventory = read("inventory.json")
    drivers = inventory["drivers"]
    interactions = None
    if inventory["scope"]["strict_linux_l2"] != "unmeasured" or "l2" in inventory:
        interactions = validate_option_replay(inventory["l2"], backend)
        if inventory["l2"]["counts"] != interactions:
            raise ValueError("incorrect option interaction totals")
    if drivers.keys() != _DRIVERS or any(
        driver["elf_probes"].keys() != {probe.name for probe in PROBES}
        for driver in drivers.values()
    ):
        raise ValueError("missing build probes")
    for driver in drivers.values():
        for probe in PROBES:
            expected = {
                "throw": {"build-failed"},
                "lto-export-control": {"build-failed", "same-observation"},
                "tuning-control": {"same-observation"},
            }.get(probe.name, {"export-lost" if probe.export else "size-changed"})
            if driver["elf_probes"][probe.name]["result"] not in expected:
                raise ValueError(f"unexpected ELF result for {probe.name}")
    product = read("product/receipt.json")["summary"]
    if (
        product["foreign_profiles"] != ["fortran", "go", "rust"]
        or product["foreign_cases"] != 6
        or product["projected_withdrawals"] != 10
        or product["projected_controls"] != 2
    ):
        raise ValueError("incomplete product replay")
    wheel = read("wheel.json")
    validate(wheel)
    return {
        "backend": backend,
        "focused_clients": focused,
        "diagnostics": dict(counts),
        "clients": clients,
        "option_interactions": interactions,
        "inventory": {cc: row["counts"] for cc, row in drivers.items()},
        "packet": _flags(read("flags.json")),
        "installed_packet": _packages(read("packages.json")),
        "product": product,
        "wheel": {
            name: {"result": row["client"]["result"], "verdict": row["verdict"]}
            for name, row in wheel["cases"].items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    args = parser.parse_args()
    report = collect(args.directory, args.backend)
    payload = json.dumps(report, indent=2, sort_keys=True)
    (args.directory / "upgrade-summary.json").write_text(
        payload + "\n", encoding="utf-8"
    )
    print(payload)


if __name__ == "__main__":
    main()
