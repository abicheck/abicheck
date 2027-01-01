# SPDX-License-Identifier: Apache-2.0
"""Test reconstruction from two modes on freshly built ELF readers.

python -B -m formal.experiments.alias_combined --out /tmp/joint --compiler gcc --check-lean

The two pages are changed separately. For combined denials, deny the
data page first. Compare actual results with predictions derived from
only open and protectData. No linked fixture is skipped.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import alias_reads as alias, data_relocation as data, needed_graph as graph
from .page_combined import BOTH, FIRST, MARK


def infer(normal: dict[str, Any], denied: dict[str, Any], mode: str) -> dict[str, Any]:
    if "Slot" in mode:
        result = dict(signal="SIGSEGV", reader="a", rip=7, si_addr=alias.SLOT)
    elif mode == "open" or "values" in denied:
        return normal
    else:
        result = denied.copy()
    result["si_code"] = "SEGV_ACCERR" if mode.startswith("protect") else "SEGV_MAPERR"
    return result


def campaign(
    root: Path, cc: str, fixture_cc: str, std: str, check_lean: bool
) -> dict[str, Any]:
    fixtures = (*alias.CASES, *alias.EDGES)
    original = alias.campaign(root, fixture_cc, std, False, fixtures)
    if alias.PROBE.count(MARK) != 1:
        raise ValueError("unexpected page probe source")
    source = root / "combined.c"
    source.write_text(alias.PROBE.replace(MARK, MARK + FIRST), encoding="ascii")
    (root / "pair").rename(root / "single")
    subprocess.run(
        [cc, "-std=c17", "-O2", source, "-o", root / "pair", "-ldl"], check=True
    )
    rows = []
    for case, prior in zip(fixtures, original, strict=True):
        if prior["failure"]:
            continue
        modes = {}
        for mode in (*alias.MODES, *BOTH):
            observed = alias.run_mode(root, case, mode)
            reference = infer(
                prior["modes"]["open"], prior["modes"]["protectData"], mode
            )
            if observed != reference:
                raise ValueError(
                    f"{case.name}/{mode}: got {observed}, expected {reference}"
                )
            modes[mode] = observed
        predicted = None
        if check_lean:
            result = alias.inspect(root, root / case.name, predict=True)
            if result.returncode:
                raise ValueError(f"{case.name}: {result.stderr}")
            predicted = json.loads(result.stdout)
            # The native comparison above includes the faulting instruction,
            # si_code, address and first return. Check the corresponding
            # normalized event, too, including the byte index and exit.
            events = {k: prior["expected"][k.split("+")[0]] for k in modes}
            if predicted != events:
                raise ValueError(f"{case.name}: {predicted} disagrees with {events}")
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
                predicted=predicted,
            )
        )
    if len(rows) != 15:
        raise ValueError("unexpected number of linked fixtures")
    return dict(
        original_probe=graph.identity(root / "single"),
        combined_probe=graph.identity(root / "pair"),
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
    print("15 fixtures × 9 modes per language (C17 and C++17)")


if __name__ == "__main__":
    main()
