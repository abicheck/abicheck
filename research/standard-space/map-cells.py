"""Run related Forge registry cells and report remaining map obligations."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME, default_config
from abiforge.model.linux_coverage_map import obligations
from abiforge.model.operation_inventory import PROBES, RELATED
from abiforge.operators import matrix
from abiforge.run.cells import CellContext, run_cell
from abiforge.run.harness import label_toolchain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--silent-inventory",
        action="store_true",
        help="also replay operator/seed pairs in the 80-candidate frozen-client inventory",
    )
    args = parser.parse_args()
    rows = {
        key: {"operation": operation, "control": control, "cells": []}
        for key, (operation, control) in obligations().items()
    }
    assigned = {label for _, labels in PROBES.values() for label in labels.split()}
    if assigned != rows.keys():
        raise ValueError(f"map/probe mismatch: {assigned ^ rows.keys()}")
    registry = list(matrix())
    selected = set(RELATED.values())
    if args.silent_inventory:
        inventory = (
            Path(__file__).resolve().parents[1]
            / "onedal-coverage/frozen-client-witness-inventory.md"
        )
        selected.update(re.findall(r"^- `([a-z0-9_]+)`$", inventory.read_text(), re.M))
    missing = selected - {op.name for op, _ in registry}
    if missing or RELATED.keys() - rows.keys():
        raise ValueError(
            f"map/registry drift: {missing}, {RELATED.keys() - rows.keys()}"
        )
    toolchain = label_toolchain("gcc")
    results = {}
    probes = {}
    with tempfile.TemporaryDirectory() as temp:
        here = Path(__file__).resolve().parent
        for name, (entry, labels) in PROBES.items():
            receipt = Path(temp) / f"{name}.json"
            command = entry.split()
            if command[0] != "-m":
                command[0] = str(here / command[0])
            subprocess.run(
                [sys.executable, *command, str(receipt), "--backend", args.backend],
                cwd=here.parents[1],
                env={**os.environ, "PYTHONPATH": str(here.parents[1])},
                check=True,
            )
            probes[name] = json.loads(receipt.read_text())
            for label in labels.split():
                rows[label].setdefault("probes", []).append(name)
            if isinstance(probes[name], dict) and "coverage" in probes[name]:
                for label in probes[name]["coverage"]["map_obligations"]:
                    if label not in labels.split():
                        raise ValueError(f"{name} claims unassigned obligation {label}")
                    rows[label].setdefault("exhaustive_projections", []).append(name)
        ctx = CellContext.at(Path(temp))
        for op, seed in registry:
            if op.name not in selected:
                continue
            config = replace(
                default_config(seed.lang, toolchain),
                stripped=True,
                header_backend=args.backend,
            )
            if seed.lang == "c" and op.requires(config):
                newer = replace(config, std=STANDARD_BY_NAME["c23"])
                if not op.requires(newer):
                    config = newer
            cell = run_cell(op, seed, config, ctx)
            key = f"{op.name}/{seed.name}"
            results[key] = dict(
                config=config.build_id,
                status=cell.status,
                reason=cell.reason,
                verdict=cell.verdict,
                classification=cell.cls,
                pairs=cell.pair_rows(),
                findings=sorted({(f.kind, f.symbol) for f in cell.findings}),
            )
            for row, edit in RELATED.items():
                if edit == op.name:
                    rows[row]["cells"].append(key)
    args.output.write_text(
        json.dumps(
            dict(
                map=rows,
                probes=probes,
                cells=results,
                backend=args.backend,
                producer=toolchain.id,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
