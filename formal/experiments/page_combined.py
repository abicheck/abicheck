# SPDX-License-Identifier: Apache-2.0
"""Exercise all nine post-binding policies on fresh Linux x86-64 fixtures.

python -B -m formal.experiments.page_combined --out /tmp/combined --compiler gcc

First run the unmodified five-mode probe. Extend only the temporary helper
to deny the data page *before* the slot page. Check which instruction
faults first, including when the two denials have different signal codes.
This native cross-check leaves the five-mode Lean certificates unchanged.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import data_relocation as data, needed_graph as graph, page_access as page

BOTH = tuple(
    f"{slot}+{last}"
    for slot, last in product(
        ("protectSlot", "unmapSlot"), ("protectData", "unmapData")
    )
)
MARK = "    const char *mode = argv[1];"
FIRST = r"""
    const char *extra = strchr(mode, '+');
    if (extra) {
        void *data = (void *)(base + 12288);
        if (!strcmp(extra, "+protectData")) {
            if (mprotect(data, 4096, PROT_NONE)) return 100;
        } else if (!strcmp(extra, "+unmapData")) {
            if (munmap(data, 4096)) return 101;
        } else return 102;
    }
"""


def campaign(
    root: Path, cc: str, fixture_cc: str, std: str, check_lean: bool
) -> dict[str, Any]:
    original = page.campaign(root, fixture_cc, std, False)
    if page.PROBE.count(MARK) != 1:
        raise ValueError("unexpected page probe source")
    source = root / "combined.c"
    source.write_text(page.PROBE.replace(MARK, MARK + FIRST), encoding="ascii")
    (root / "page").rename(root / "single")
    subprocess.run(
        [cc, "-std=c17", "-O2", source, "-o", root / "page", "-ldl"], check=True
    )
    rows = []
    for case, prior in zip(page.CASES, original, strict=True):
        modes = {}
        for mode in (*page.MODES, *BOTH):
            observed = page.run_mode(root, case, mode)
            reference = prior["modes"][mode.split("+")[0]]
            if observed != reference:
                raise ValueError(
                    f"{case.name}/{mode}: got {observed}, expected {reference}"
                )
            modes[mode] = observed
        if check_lean:
            result = page.inspect(root, root / case.name)
            if result.returncode:
                raise ValueError(f"{case.name}: {result.stderr}")
            # Compare all nine rows with separate runs of the Lean interpreter.
            actual = {}
            for mode, event in modes.items():
                if "values" in event:
                    actual[mode] = dict(
                        status="returned",
                        values=event["values"],
                        exit=prior["native_exit"],
                    )
                else:
                    addr, pc = event["si_addr"], event["rip"]
                    actual[mode] = dict(
                        status="fault",
                        pc=pc,
                        offset=addr,
                        index=addr - (page.SLOT if pc == 7 else case.addend),
                        reason="protected"
                        if event["si_code"] == "SEGV_ACCERR"
                        else "unmapped",
                    )
            if json.loads(result.stdout) != actual:
                raise ValueError(
                    f"{case.name}: {result.stdout} disagrees with {actual}"
                )
        for name, info in prior["files"].items():
            path = (root if name == "client" else root / case.name) / name
            if graph.identity(path) != info["sha256"]:
                raise ValueError(f"{path}: changed input during combined replay")
        rows.append(
            dict(
                case=case.name,
                files={k: v["sha256"] for k, v in prior["files"].items()},
                original=prior["modes"],
                modes=modes,
            )
        )
    return dict(
        original_probe=graph.identity(root / "single"),
        combined_probe=graph.identity(root / "page"),
        cases=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--check-lean", action="store_true")
    args = parser.parse_args()
    cc = args.compiler
    cpp = "clang++" if cc == "clang" else "g++"
    results = {}
    for std, fixture_cc in (("c17", cc), ("c++17", cpp)):
        with TemporaryDirectory() as temp:
            results[std] = campaign(
                Path(temp).resolve(), cc, fixture_cc, std, args.check_lean
            )
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ fixtures or normalized observations differ")
    tools = {}
    for tool in (cc, cpp, graph.LINK[0]):
        version = subprocess.check_output([tool, "--version"], text=True)
        tools[tool] = version.splitlines()[0]
    args.out.mkdir(parents=True, exist_ok=True)
    data.write_json(
        args.out / "receipt.json",
        dict(
            tools=tools,
            checked_lean=args.check_lean,
            glibc=os.confstr("CS_GNU_LIBC_VERSION"),
            results=results,
        ),
    )
    print(f"{len(page.CASES)} fixtures × 9 modes per language (C17 and C++17)")


if __name__ == "__main__":
    main()
