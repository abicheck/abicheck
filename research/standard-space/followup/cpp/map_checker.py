"""Check construction, casts and exception clients against L2 on the same DSO."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from run import EXPECTED, HERE, build_provider

from abiforge.checkers.abicheck import CHECKER, snapshot


def compare(root, backend):
    rows = []
    compiler = os.environ.get("CXX", "g++")
    for variant, expected in EXPECTED.items():
        directory = root / variant
        directory.mkdir()
        build_provider(directory, compiler, variant)
        defines = {
            "private-right": ["-DPRIVATE_RIGHT"],
            "private-error": ["-DPRIVATE_ERROR"],
        }
        header = directory / "api.hpp"
        with header.open("w") as out:
            subprocess.run(
                [compiler, "-E", "-P", *defines.get(variant, []), HERE / "api.hpp"],
                stdout=out,
                check=True,
            )
        lib = directory / "libp.so"
        current = snapshot(
            lib, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if variant == "baseline":
            baseline = current
            subprocess.run(
                [
                    compiler,
                    "-std=c++11",
                    HERE / "client.cc",
                    "-L",
                    directory,
                    "-lp",
                    "-o",
                    root / "client",
                ],
                check=True,
            )
            subprocess.run(
                [
                    compiler,
                    "-std=c++11",
                    HERE / "cleanup.cc",
                    "-L",
                    directory,
                    "-lp",
                    "-o",
                    root / "cleanup",
                ],
                check=True,
            )
        cleanup = subprocess.check_output(
            [root / "cleanup"],
            text=True,
            timeout=10,
            env={**os.environ, "LD_LIBRARY_PATH": str(directory)},
        )
        if cleanup != ("3215" if variant == "private-error" else "3214"):
            raise ValueError((variant, cleanup))
        actual = tuple(
            map(
                int,
                subprocess.check_output(
                    [root / "client"],
                    text=True,
                    timeout=10,
                    env={**os.environ, "LD_LIBRARY_PATH": str(directory)},
                )
                .strip()
                .split(","),
            )
        )
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        rows.append(
            dict(
                variant=variant,
                cleanup=cleanup,
                actual=actual,
                expected=expected,
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
        )
        if actual != expected:
            raise ValueError(rows[-1])
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        rows = compare(Path(temp), args.backend)
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
    required = {
        "vtt-entry": ("VTT_ENTRY_TARGET_CHANGED", "_ZTT1D"),
        "private-right": ("RTTI_INHERITANCE_CHANGED", "_ZTI1D"),
        "private-error": ("RTTI_INHERITANCE_CHANGED", "_ZTI8Specific"),
    }
    for row in rows:
        if row["variant"] == "baseline":
            if row["verdict"] != "NO_CHANGE" or row["findings"]:
                raise ValueError(row)
        elif (
            row["verdict"] != "BREAKING"
            or required[row["variant"]] not in row["findings"]
        ):
            raise ValueError(row)
