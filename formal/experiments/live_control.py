# SPDX-License-Identifier: Apache-2.0
"""Replay the adjacent relocation table on fresh ELF fixtures only.

bash formal/experiments/live_replay.sh /tmp/live gcc

Build and run in a private temporary tree. The output directory is only
populated after both language campaigns and both Lean comparisons succeed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import owner_compare, owner_reads as owners
from .data_relocation import write_json
from .live_tables import require
from .owner_reads import LEFT, MODES, RIGHT, SHARED


def control(tmp: Path, std: str, boundary: dict[str, Any]) -> dict[str, Any]:
    # Keep this extra layout outside the campaign's file inventory. It has
    # the same exports, addends and values as the ordinary equal owner.
    source = tmp / "images" / std
    root = tmp / "controls" / std
    case = owners.Scenario("boundary", "equal", None)
    directory = root / case.name
    for role in case.order:
        (directory / role).mkdir(parents=True)
    for name in ("client", "probe", LEFT, RIGHT, "observer"):
        shutil.copy2(source / name, root / name)
    shutil.copy2(tmp / "boundary" / SHARED, directory / "early" / SHARED)
    fixed = owners.host(root)
    require(fixed == owners.host(source), "changed host")
    files = owners.inputs(root, case)
    require(files["early"]["sha256"] == boundary["sha256"], "changed boundary")

    native = owners.execute(root, case, "client")
    probe = owners.execute(root, case, "probe")
    values = list(struct.unpack("<II", (directory / "probe.bin").read_bytes()))
    require((native, probe, values) == (119, 0, [7, 7]), (std, native, probe, values))
    modes = {m: owners.observe(root, case, m, fixed["got"]) for m in MODES}
    write_json(directory / "modes.json", modes)
    observed = owners.observation(root, case, native, probe)
    require(owners.host(root) == fixed and observed["files"] == files, "changed inputs")
    write_json(directory / "receipt.json", observed)
    lean = owner_compare.inspect(root, case)
    require(
        lean == {k: observed[k] for k in ("route", "expected")}, (std, lean, observed)
    )
    return dict(host=fixed, exit=native, probe_exit=probe, values=values, lean=lean)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("use a new or empty output directory")
    with TemporaryDirectory() as temp:
        tmp = Path(temp).resolve()
        images = tmp / "images"
        run = [sys.executable, "-B", "-m"]
        subprocess.run(
            [
                *run,
                "formal.experiments.owner_reads",
                "--compiler",
                args.compiler,
                "--out",
                images,
            ],
            check=True,
        )
        standards = ("c17", "c++17")
        subprocess.run(
            [
                *run,
                "formal.experiments.live_tables",
                *(images / s for s in standards),
                "--out",
                tmp / "tables.json",
                "--boundary",
                tmp / "boundary",
            ],
            check=True,
        )
        tables = json.loads((tmp / "tables.json").read_text(encoding="utf-8"))
        boundary = tables["boundary"]
        checks = {std: control(tmp, std, boundary) for std in standards}
        require(checks["c17"] == checks["c++17"], "C and C++ control results differ")
        result = dict(compiler=args.compiler, boundary=boundary, checks=checks)
        write_json(tmp / "control.json", result)
        shutil.copytree(tmp, args.out, dirs_exist_ok=True)
    print(
        f"{args.compiler}: both adjacent owners returned [7, 7], exit 119, all modes matched Lean"
    )


if __name__ == "__main__":
    main()
