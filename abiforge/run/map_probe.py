"""Common command line and receipt metadata for Linux x86-64 map experiments."""

import argparse
import json
import platform
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path


def run_probe(description: str | None, measure: Callable, compiler: str) -> None:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x86-64")
    with tempfile.TemporaryDirectory() as temp:
        rows = measure(Path(temp), args.backend)
    report = {
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "target": subprocess.check_output(
            [compiler, "-dumpmachine"], text=True
        ).strip(),
        "backend": args.backend,
        "rows": rows,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
