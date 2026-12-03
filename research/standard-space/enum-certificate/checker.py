"""Pair signed enum endpoint observations with L2 comparisons on the same providers."""

import argparse
import itertools
import json
import os
import platform
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from signed_promotions import CASES, run

from abiforge.checkers.abicheck import CHECKER, snapshot


def campaign(root, drivers, backend):
    jobs = [
        (root, index, *profile)
        for index, profile in enumerate(
            itertools.product(drivers, (False, True), CASES)
        )
    ]
    with ThreadPoolExecutor(4) as pool:
        profiles = list(pool.map(run, jobs))
    snapshots = {}
    for profile in profiles:
        index = profile["index"]
        directory = root / str(index)
        flag = "-fshort-enums" if profile["short"] else "-fno-short-enums"
        snapshots[index] = snapshot(
            directory / "libprobe.so",
            [directory / "api.hpp"],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=f"-std=c++17 {flag}",
        )

    comparisons = []
    for case, _, _, lo, hi in CASES:
        peers = [p for p in profiles if p["case"] == case]
        for old, new in itertools.product(peers, repeat=2):
            before, after = old["index"], new["index"]
            out = subprocess.check_output(
                [root / str(before) / "client"],
                text=True,
                timeout=10,
                env={**os.environ, "LD_LIBRARY_PATH": str(root / str(after))},
            )
            observed = list(map(int, out.split()))
            low = lo % 2**64
            if observed != [
                old["width"],
                int(old["signed"]),
                old["promotion"],
                low,
                low,
                hi,
                hi,
                after,
            ]:
                raise ValueError((old, new, observed))
            _judgement = CHECKER.judge(snapshots[before], snapshots[after])
            verdict, _, _, findings = (
                _judgement.verdict,
                _judgement.kinds,
                _judgement.disclosed,
                _judgement.findings,
            )
            sizes_differ = old["width"] != new["width"]
            pairs = sorted({(f.kind, f.symbol) for f in findings})
            comparisons.append(
                dict(
                    old=before,
                    new=after,
                    case=case,
                    observed=observed,
                    expected_verdict="BREAKING" if sizes_differ else "NO_CHANGE",
                    expected_findings=[("ENUM_UNDERLYING_SIZE_CHANGED", "Code")]
                    if sizes_differ
                    else [],
                    verdict=verdict,
                    findings=pairs,
                )
            )
    return dict(profiles=profiles, comparisons=comparisons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--driver",
        action="append",
        dest="drivers",
        help="producer and client compiler; repeat to cross toolchains",
    )
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x86-64")
    drivers = args.drivers or ["g++"]
    with tempfile.TemporaryDirectory() as temp:
        report = campaign(Path(temp), drivers, args.backend)
    report["backend"] = args.backend
    report["compilers"] = {
        d: subprocess.check_output([d, "--version"], text=True).splitlines()[0]
        for d in drivers
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for row in report["comparisons"]:
        if row["verdict"] != row["expected_verdict"] or not set(
            row["expected_findings"]
        ).issubset(row["findings"]):
            raise ValueError(row)


if __name__ == "__main__":
    main()
