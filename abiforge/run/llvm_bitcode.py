# SPDX-License-Identifier: Apache-2.0
"""Build and compare LLVM bitcode pairs that change only the module ABI."""

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from abiforge.checkers.tools import run_tool

_OLD = """
target triple = "x86_64-unknown-linux-gnu"

define i8 @argument(i8 signext %value) { ret i8 %value }
define signext i8 @result(i8 %value) { ret i8 %value }
define fastcc void @convention() { ret void }
define weak void @removed() { ret void }
define internal void @local() { ret void }
"""
_NEW = """
target triple = "x86_64-unknown-linux-gnu"

define i8 @argument(i8 zeroext %value) { ret i8 %value }
define zeroext i8 @result(i8 %value) { ret i8 %value }
define coldcc void @convention() { ret void }
define void @added() { ret void }
"""
EXPECTED = {
    ("calling_convention_changed", "convention"),
    ("func_added", "added"),
    ("func_params_changed", "argument"),
    ("func_removed", "removed"),
    ("func_return_changed", "result"),
}


def replay(out: Path, llvm_as: str) -> dict[str, Any]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    checker = [sys.executable, "-m", "abicheck"]
    modules = []
    snapshots = []
    for side, source in (("old", _OLD), ("new", _NEW)):
        ir = out / f"{side}.ll"
        ir.write_text(source)
        module = out / f"{side}.bc"
        fill = run_tool(
            [llvm_as, str(ir), "-o", str(module)],
            out / f"{side}-assemble.log",
            timeout=30,
        )
        if fill.exit != 0:
            raise RuntimeError(f"Failed assembling {ir}: {fill.to_json()}")
        modules.append(str(module))
        snapshot = out / f"{side}.json"
        dumped = run_tool(
            [*checker, "dump", str(module), "-o", str(snapshot)],
            out / f"{side}-dump.log",
            timeout=60,
        )
        if dumped.exit != 0:
            raise RuntimeError(f"Failed extracting {module}: {dumped.to_json()}")
        snapshots.append(str(snapshot))

    results = {}
    for mode, inputs in (("live", modules), ("stored", snapshots)):
        report = out / f"{mode}.json"
        compared = run_tool(
            [*checker, "compare", *inputs, "-o", f"json={report}"],
            out / f"{mode}.log",
            timeout=60,
        )
        findings = (
            {
                (c["kind"], c["symbol"])
                for c in json.loads(report.read_text())["changes"]
            }
            if report.is_file()
            else set()
        )
        results[mode] = {
            "matches": compared.exit == 4 and findings == EXPECTED,
            "findings": sorted(findings),
            "comparison": compared.to_json(),
        }
    (out / "receipt.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--llvm-as", default="llvm-as")
    args = parser.parse_args()
    llvm_as = shutil.which(args.llvm_as)
    if not llvm_as:
        parser.error(f"assembler not found: {args.llvm_as}")
    return int(not all(row["matches"] for row in replay(args.out, llvm_as).values()))


if __name__ == "__main__":
    raise SystemExit(main())
