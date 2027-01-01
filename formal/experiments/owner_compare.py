# SPDX-License-Identifier: Apache-2.0
"""Compare OwnerInspect with recorded native searches, bindings and reads.

python -B -m formal.experiments.owner_compare IMAGES/c17 --out checked.json

Only the Lean file reader runs. The archived ELF files are inert inputs.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from .data_relocation import write_json
from .owner_reads import BEFORE, CASES, LEFT, RIGHT, SHARED, Scenario, host, recheck


def inspect(root: Path, case: Scenario) -> dict[str, Any]:
    dirs = [
        root / case.name / k / SHARED if getattr(case, k) else "-" for k in case.order
    ]
    before = root / "preload" / case.before / BEFORE if case.before else "-"
    result = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "OwnerInspect.lean",
            "--",
            root / "client",
            root / LEFT,
            root / RIGHT,
            *dirs,
            before,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise ValueError(f"{case.name}: Lean rejected the inputs: {result}")
    return json.loads(result.stdout)


def compare(root: Path) -> dict[str, Any]:
    report = json.loads((root / "receipt.json").read_text(encoding="utf-8"))
    if report["host"] != host(root):
        raise ValueError(f"{root}: changed host")
    checked = {}
    for case, row in zip(CASES, report["cases"], strict=True):
        if row != recheck(root, case):
            raise ValueError(f"{case.name}: inconsistent receipts")
        expected = {k: row[k] for k in ("route", "expected")}
        observed = inspect(root, case)
        if observed != expected:
            raise ValueError(f"{case.name}: expected {expected}, got {observed}")
        checked[case.name] = observed
    return dict(compiler=report["compiler"], standard=report["standard"], cases=checked)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.root.resolve())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.out, result)
    print(f"{args.root}: {len(CASES)} native deployments matched Lean")


if __name__ == "__main__":
    main()
