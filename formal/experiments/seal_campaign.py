# SPDX-License-Identifier: Apache-2.0
"""Record ordered loader evidence, running only freshly built private fixtures."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import owner_reads as owners
from .data_relocation import write_json
from .live_compare import BOUNDARY
from .live_tables import boundary, require
from .seal_native import DISCOVERY, MORE, SCENARIOS, acquire


def campaign(
    root: Path, family: str, std: str, *, discovery: bool = False
) -> dict[str, Any]:
    cc = family if std == "c17" else {"gcc": "g++", "clang": "clang++"}[family]
    owners.build(root, cc, std, cases=owners.CASES + (MORE if discovery else ()))
    fixed = owners.host(root)
    boundary(root / BOUNDARY.name / "early")
    (root / BOUNDARY.name / "late").mkdir()
    cases = {}
    for case in (DISCOVERY if discovery else SCENARIOS).values():
        files = owners.inputs(root, case)
        directory = root / case.name
        normal = owners.execute(root, case, "client")
        probe = owners.execute(root, case, "probe")
        traced = acquire(root, case, directory / "trace", discovery=discovery)
        require(normal == traced["exit"], case.name)
        require(owners.inputs(root, case) == files, case.name)
        cases[case.name] = dict(files=files, normal=normal, probe=probe, trace=traced)
    require(owners.host(root) == fixed, "host changed")

    def version(tool: str) -> str:
        return subprocess.check_output([tool, "--version"], text=True).splitlines()[0]

    return dict(
        compiler=version(cc),
        standard=std,
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        linker=version("ld.bfd"),
        strace=version("strace"),
        host=fixed,
        cases=cases,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument(
        "--discovery", action="store_true", help="also save file operations"
    )
    args = parser.parse_args()
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("use a new or empty directory")
    for std in ("c17", "c++17"):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            require(not any(c in str(root) for c in ":; \t\r\n$"), "unexpected path")
            receipt = campaign(root, args.compiler, std, discovery=args.discovery)
            write_json(root / "receipt.json", receipt)
            shutil.copytree(root, args.out / std)
            print(args.compiler, std, len(receipt["cases"]), "traces")


if __name__ == "__main__":
    main()
