"""Pair frozen covariant-return observations with a header and ELF comparison."""

import os
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

HERE = Path(__file__).resolve().parent


def measure(root, backend):
    cc = os.environ.get("CXX", "g++")
    rows = []
    for stage, flags in (("baseline", []), ("swapped", ["-DSWAP"])):
        path = root / stage
        path.mkdir()
        so = path / "libprobe.so"
        subprocess.run(
            [
                cc,
                "-std=c++17",
                "-shared",
                "-fPIC",
                "-s",
                *flags,
                HERE / "provider.cc",
                "-o",
                so,
            ],
            check=True,
        )
        header = path / "api.hpp"
        with header.open("w") as stream:
            subprocess.run(
                [cc, "-E", "-P", *flags, HERE / "api.hpp"], stdout=stream, check=True
            )
        current = snapshot(
            so, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if stage == "baseline":
            baseline = current
            subprocess.run(
                [
                    cc,
                    "-std=c++17",
                    HERE / "client.cc",
                    "-L",
                    path,
                    "-lprobe",
                    "-o",
                    root / "client",
                ],
                check=True,
            )
        observed = subprocess.check_output(
            [root / "client"],
            timeout=10,
            text=True,
            env={**os.environ, "LD_LIBRARY_PATH": str(path)},
        ).strip()
        expected = "1 1 0" if stage == "swapped" else "1 1 1"
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        row = dict(
            stage=stage,
            expected=expected,
            actual=observed,
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if observed != expected or verdict != (
            "BREAKING" if stage == "swapped" else "NO_CHANGE"
        ):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, os.environ.get("CXX", "g++"))
