# SPDX-License-Identifier: Apache-2.0
"""Replay each discovery receipt against two different ELF data owners.

python -B -m formal.experiments.discover_pairs --out /tmp/pairs --compiler gcc
python -B -m formal.experiments.discover_pairs --replay /tmp/pairs

The two runs can have different PIDs and load addresses. Within each row
of the replay matrix every diagnostic byte, syscall and exit is fixed.
The separate word probe and file digests identify the native diagonal.
Neither is supplied to Lean. Only fresh private fixtures are executed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from elftools.elf.elffile import ELFFile

from . import alias_reads as alias, owner_reads as owners
from .data_relocation import LEFT, RIGHT, SHARED, write_json
from .discover_compare import evidence, inspect
from .live_tables import require
from .needed_graph import identity
from .phase_compare import same, unique
from .seal_compare import Report, compare, tape
from .seal_native import DISCOVERY, acquire

CASE = DISCOVERY["reversed"]
SELECTED = Path(CASE.name) / "late" / SHARED
SHADOW = Path(CASE.name) / "early" / SHARED
FIXED = ("client", "probe", LEFT, RIGHT, str(SHADOW))
VARIANTS = {
    "old": owners.PRIMARY["disjoint"],
    "new": alias.Case("changed", (0, 4), (6, 27, 0)),
}


def capture(
    root: Path, out: Path, cc: str, std: str, variants: dict[str, alias.Case]
) -> None:
    require(not any(c in str(root) for c in ":; \t\r\n$"), "unexpected path")
    alias.build(root, cc, std, (owners.PRIMARY["equal"], *variants.values()))
    for path in (SHADOW, SELECTED):
        (root / path).parent.mkdir(parents=True)
    for name in (LEFT, RIGHT):
        shutil.copyfile(root / "equal" / name, root / name)
    shutil.copyfile(root / "equal" / SHARED, root / SHADOW)
    fixed = {name: identity(root / name) for name in FIXED}
    runs = {}
    for label, spec in variants.items():
        shutil.copyfile(root / spec.name / SHARED, root / SELECTED)
        files = owners.inputs(root, CASE)
        normal = owners.execute(root, CASE, "client")
        probe = owners.execute(root, CASE, "probe")
        dest = out / label
        directory = dest / CASE.name
        traced = acquire(root, CASE, directory / "trace", discovery=True)
        require(files == owners.inputs(root, CASE), label)
        for path in (*FIXED, SELECTED):
            (dest / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / path, dest / path)
        for name in ("client.log", "probe.log", "probe.bin"):
            shutil.copyfile(root / CASE.name / name, directory / name)
        runs[label] = dict(files=files, normal=normal, probe=probe, trace=traced)
    tools = {
        tool: subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
        for tool in (cc, "ld.bfd", "strace")
    }
    write_json(
        out / "receipt.json",
        dict(
            source=str(root),
            standard=std,
            glibc=os.confstr("CS_GNU_LIBC_VERSION"),
            tools=tools,
            fixed=fixed,
            runs=runs,
        ),
    )


def offsets(root: Path, variants: dict[str, alias.Case]) -> list[int]:
    """The ELF files must agree outside the two RELATIVE target words."""
    first = root / next(iter(variants)) / SELECTED
    with first.open("rb") as stream:
        elf = ELFFile(stream)
        positions = []
        for rel in elf.get_section_by_name(".rela.dyn").iter_relocations():
            (p,) = elf.address_offsets(rel["r_addend"], 4)
            positions.append(p)
    template = bytearray(first.read_bytes())
    for label, spec in variants.items():
        for p, word in zip(positions, spec.words[:2], strict=True):
            struct.pack_into("<I", template, p, word)
        require(template == (root / label / SELECTED).read_bytes(), label)
    return positions


def matrix_check(
    root: Path, variants: dict[str, alias.Case], arguments: dict[str, int]
) -> Report:
    saved = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    require(
        saved["standard"] == root.name
        and saved["runs"].keys() == variants.keys() == arguments.keys(),
        root,
    )
    positions = offsets(root, variants)
    matrix = {}
    for label, spec in variants.items():
        files = root / label
        require(saved["fixed"] == {k: identity(files / k) for k in FIXED}, label)
        alias.owner(files / SELECTED, spec)
        row = compare(files, CASE, saved["runs"][label], False)
        require(row["values"] == list(spec.words[:2]) and row["exit"] == 123, row)
        x, y = row["values"]
        require((16 * x + y) % (1 << 32) == arguments[label], label)
        trace = files / CASE.name / "trace"
        require(
            f"needed by {saved['source']}/client [0]".encode()
            in (trace / "loader.log").read_bytes(),
            "different original path",
        )
        require(
            (trace / "discovery.log")
            .read_bytes()
            .splitlines()[-1]
            .startswith(f"exit({arguments[label]})".encode()),
            "different exit argument",
        )
        observed = evidence(files, CASE, row, False)
        ops, _ = tape(trace)
        # Preserve the receipt and every file except the selected data DSO.
        answers = {}
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            shutil.copytree(trace, work / CASE.name / "trace")
            for path in ("client", LEFT, RIGHT, SHADOW):
                (work / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(files / path, work / path)
            (work / SELECTED).parent.mkdir()
            for image, candidate in variants.items():
                shutil.copyfile(root / image / SELECTED, work / SELECTED)
                reject = arguments[label] != arguments[image]
                answer = inspect(
                    work, CASE, saved["runs"][label]["trace"], ops, reject=reject
                )
                if reject:
                    answers[image] = "rejected"
                    continue
                expected = {
                    k: observed[k]
                    for k in (
                        "winner",
                        "preload",
                        "attempts",
                        "stop",
                        "prefix_bytes",
                        "file_ops",
                    )
                }
                require(
                    same(answer, dict(**expected, values=list(candidate.words[:2]))),
                    (label, image, answer),
                )
                answers[image] = answer["values"]
        matrix[label] = dict(
            loader_sha256=identity(trace / "loader.log"),
            discovery_sha256=identity(trace / "discovery.log"),
            owner_sha256=identity(files / SELECTED),
            exit=row["exit"],
            native_probe=row["values"],
            lean_by_owner=answers,
        )
    return dict(file_offsets=positions, by_trace=matrix)


def check(root: Path) -> Report:
    return matrix_check(root, VARIANTS, {"old": 123, "new": 123})


def run(
    description: str | None,
    variants: dict[str, alias.Case],
    verify: Callable[[Path], Report],
) -> None:
    parser = argparse.ArgumentParser(description=description)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    if (
        args.out
        and args.out.exists()
        and (not args.out.is_dir() or any(args.out.iterdir()))
    ):
        parser.error("use a new or empty output directory")
    for std in ("c17", "c++17"):
        folder = (args.out or args.replay).resolve() / std
        if args.out:
            cc = (
                args.compiler
                if std == "c17"
                else {"gcc": "g++", "clang": "clang++"}[args.compiler]
            )
            with TemporaryDirectory() as tmp:
                capture(Path(tmp).resolve(), folder, cc, std, variants)
        for p in folder.rglob("*"):
            require(not p.is_symlink() and (p.is_file() or p.is_dir()), p)
        report = verify(folder)
        path = folder / "checks.json"
        if args.out:
            write_json(path, report)
        else:
            require(
                same(report, json.loads(path.read_bytes(), object_pairs_hook=unique)),
                folder,
            )
        n = len(variants)
        print(folder, f"verified {n} traces × {n} owners", report["file_offsets"])


def main() -> None:
    run(__doc__, VARIANTS, check)


if __name__ == "__main__":
    main()
