# SPDX-License-Identifier: Apache-2.0
"""Verify reuse of a wheel AST comparison at a fixed installation path."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.run.pypi_constraint_plan import cxx_constraint_entries


def _wheel_root(unit: str, entry: str) -> str:
    suffix = "/" + entry
    for include in re.findall(r'^\s*#include\s+"([^"]+)"', unit, re.MULTILINE):
        if include.endswith(suffix):
            return include.removesuffix(suffix)
    raise ValueError(f"Missing expected wheel include {entry}")


def check(
    receipt: Path,
    plan: Path,
    wheel_headers: Path,
    timeout: float,
) -> dict[str, Any]:
    raw = receipt.read_bytes()
    reference = json.loads(raw)
    with plan.open(encoding="utf-8") as stream:
        candidates = list(map(json.loads, stream))
    if not candidates or any(
        row["project"] != reference["project"]
        or row["changed_headers"] != reference["changed_headers"]
        for row in candidates
    ):
        raise ValueError(
            "Variant plan must describe the same project and changed headers"
        )
    if not any(
        all(row[side] == reference[side] for side in ("old", "new"))
        for row in candidates
    ):
        raise ValueError("Variant plan must contain the reference wheel pair")
    comparison = reference["constraint_comparison"]
    batches = comparison.get("batches", [comparison])
    expected, _ = cxx_constraint_entries(reference["changed_headers"])
    if not expected or {
        entry for batch in batches for entry in batch["entries"]
    } != set(expected):
        raise ValueError("Reference batches must cover all changed C/C++ headers")
    results = []
    for batch in batches:
        if (
            batch["status"] != "reported"
            or batch.get("comparison_scope") != "clang_constraint_tables"
        ):
            raise ValueError(
                "Reference requires completed, paired Clang constraint tables"
            )
        for side in ("old", "new"):
            dependency = batch["dumps"][side]["dependencies"]
            if dependency["status"] != "recorded":
                raise ValueError(f"Missing compiler dependencies for the {side} wheel")
            argv = dependency["argv"]
            source = Path(argv[-1]).read_text(encoding="utf-8")
            root = _wheel_root(source, batch["entries"][0])
            artifacts = [reference[side], *(row[side] for row in candidates)]
            with tempfile.TemporaryDirectory(prefix="wheel-preprocessing-") as scratch:
                installed = Path(scratch) / "wheel"
                unit = Path(scratch) / "input.hpp"
                unit.write_text(
                    source.replace(root + "/", f"{installed}/"), encoding="utf-8"
                )
                args = [
                    str(installed) + flag.removeprefix(root)
                    if flag == root or flag.startswith(root + "/")
                    else flag
                    for flag in argv[: argv.index("-M")]
                ]
                if any(root in arg for arg in args):
                    raise ValueError(
                        "Could not relocate a compiler argument to the fixed wheel path"
                    )
                checks = {}
                for artifact in artifacts:
                    filename = artifact["filename"]
                    if filename in checks:
                        if checks[filename]["wheel_sha256"] != artifact["sha256"]:
                            raise ValueError(f"Conflicting wheel hashes for {filename}")
                        continue
                    target = wheel_headers / filename
                    if not (target / batch["entries"][0]).is_file():
                        raise ValueError(
                            f"Missing materialized header tree for {filename}"
                        )
                    installed.unlink(missing_ok=True)
                    installed.symlink_to(target.resolve(), target_is_directory=True)
                    step = subprocess.run(
                        [*args, "-E", "-P", str(unit)],
                        capture_output=True,
                        check=False,
                        timeout=timeout,
                    )
                    checks[filename] = {
                        "wheel_sha256": artifact["sha256"],
                        "exit": step.returncode,
                        "preprocessed_sha256": hashlib.sha256(step.stdout).hexdigest(),
                        "diagnostic": step.stderr.decode("utf-8", errors="replace")[
                            -1200:
                        ],
                    }
            baseline = checks[reference[side]["filename"]]
            for check in checks.values():
                check["same_preprocessed_input"] = (
                    check["exit"] == baseline["exit"] == 0
                    and check["preprocessed_sha256"] == baseline["preprocessed_sha256"]
                )
            results.append(
                {"side": side, "entries": batch["entries"], "checks": checks}
            )
    return {
        "project": reference["project"],
        "frontend": reference["probe_frontend"],
        "reference_receipt_sha256": hashlib.sha256(raw).hexdigest(),
        "batches": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--variant-plan", type=Path, required=True)
    parser.add_argument("--wheel-headers", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    result = check(args.receipt, args.variant_plan, args.wheel_headers, args.timeout)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return int(
        any(
            not item["same_preprocessed_input"]
            for batch in result["batches"]
            for item in batch["checks"].values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
