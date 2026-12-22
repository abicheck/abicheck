# SPDX-License-Identifier: Apache-2.0
"""Target/driver limits are separate observations, with zero detection credit."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

# Clang 19, Linux x86-64. A positive compiler exit alone proves nothing:
# require the particular driver diagnostic after compiling a working control.
LIMITS = {
    "-fpcc-struct-return": "target",
    "-freg-struct-return": "target",
    "-mrtd": "target",
    "-mcpu=x86-64": "target",
    "-fc++-abi=microsoft": "target",
    "-fno-rtti-data": "unused",
    "-fasync-exceptions": "unused",
    "-fxl-pragma-pack": "unused",
    "-fvirtual-function-elimination": "requires-lto",
    "-fvisibility-global-new-delete-hidden": "deprecated",
}


def classify_failure(flag: str, diagnostic: str) -> str:
    if (
        flag == "-mrtd"
        and "-fdefault-calling-conv=" in diagnostic
        and "not allowed with" in diagnostic
    ):
        return "target"
    if (
        flag == "-fc++-abi=microsoft"
        and "ABI 'microsoft' is not supported on target" in diagnostic
    ):
        return "target"
    if flag.split("=")[0] not in diagnostic:
        return "unknown"
    if "unsupported option" in diagnostic and "for target" in diagnostic:
        return "target"
    if "unused during compilation" in diagnostic:
        return "unused"
    if "only allowed with '-flto=full'" in diagnostic:
        return "requires-lto"
    if "is deprecated" in diagnostic:
        return "deprecated"
    return "unknown"


def probe_limits(
    work: Path, cc: str, limits: dict[str, str] = LIMITS
) -> dict[str, str]:
    def compile_object(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                cc,
                "-std=c++17",
                "-O2",
                "-g0",
                "-fPIC",
                "-Werror",
                *args,
                "-x",
                "c++",
                "-c",
                "-",
                "-o",
                os.devnull,
            ],
            cwd=work,
            input="int control(int x) {return x;}\n",
            text=True,
            capture_output=True,
            timeout=30,
            env={**os.environ, "LC_ALL": "C"},
        )

    compile_object().check_returncode()
    results = {}
    for flag, reason in limits.items():
        p = compile_object(flag)
        if p.returncode != 1 or classify_failure(flag, p.stderr) != reason:
            raise ValueError(
                f"revisit Clang target limit {flag}: exit {p.returncode}, {p.stderr[:400]}"
            )
        results[flag] = reason
    return results
