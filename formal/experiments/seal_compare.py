# SPDX-License-Identifier: Apache-2.0
"""Recheck archived startup evidence. Never execute the saved client or DSOs."""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from . import owner_reads as owners
from .data_relocation import write_json
from .live_compare import inputs
from .live_tables import require
from .owner_reads import LEFT, RIGHT, Scenario
from .phase_compare import same, unique
from .seal_native import SCENARIOS, replay

Report = dict[str, Any]


def tape(trace: Path) -> tuple[str, list[list[int]]]:
    """Numerical projection of a trace already checked by seal_log.merge."""
    args = []
    at = 0
    calls = []
    for line in (trace / "syscalls.log").read_text(encoding="ascii").splitlines():
        if line.startswith("write"):
            n = int(line.rsplit("=", 1)[1])
            at += n
            args.append(str(n))
        elif line.startswith("mprotect("):
            a, length, _ = line.removeprefix("mprotect(").split(",")
            address, size = int(a, 16), int(length)
            calls.append([at, address, size])
            args.append(f"{address}:{size}")
        else:
            require(line.startswith(("exit(", "exit_group(")), line)
    return ",".join(args), calls


def inspect(
    root: Path, case: Scenario, row: Report, ops: str, *, reject: bool = False
) -> Report:
    paths = inputs(root, case)
    bases = row["bases"]
    # Preserve the old placement convention for unused reservations only.
    placement = [
        bases["left"],
        bases["right"],
        bases["owner"] or 0x406000,
        bases["extra"] or 0x40A000,
    ]
    # Only reconstruct the strings of the original paths, never open them.
    log = root / case.name / "trace" / "loader.log"
    data = log.read_bytes()
    pid = re.match(rb" *[0-9]+:\t", data)
    orig = re.search(rb"needed by (/.+)/client \[0\]", data)
    if pid is None or orig is None:
        raise ValueError("missing diagnostic prefix or client path")
    old = Path(orig[1].decode())
    original = inputs(old, case)
    names = [
        original.get(k, "-")
        for k in ("client", LEFT, RIGHT, case.selected or "absent", "before")
    ]
    result = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "SealInspect.lean",
            "--",
            *(
                paths.get(k, "-")
                for k in ("client", LEFT, RIGHT, *case.order, "before")
            ),
            *map(str, placement),
            log,
            pid[0].decode("ascii"),
            *names,
            ops,
            str(row["exit"]),
            *row["events"],
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if reject:
        require(
            result.returncode == 1 and result.stderr.strip() == "receipt rejected",
            (case.name, result.returncode, result.stderr),
        )
        return {}
    require(result.returncode == 0, (case.name, result.stderr, result.stdout))
    return json.loads(result.stdout, object_pairs_hook=unique)


def ranges(root: Path, case: Scenario, row: Report) -> None:
    paths = inputs(root, case)
    names = {
        "client": "client",
        "left": LEFT,
        "right": RIGHT,
        "extra": "before",
        "owner": row["selected"],
    }
    for event in row["events"]:
        if not event.startswith("seal "):
            continue
        _, obj, at, count = event.split()
        with paths[names[obj]].open("rb") as stream:
            elf = ELFFile(stream)
            (relro,) = elf.iter_segments(type="PT_GNU_RELRO")
            va = relro["p_vaddr"] + row["bases"].get(obj, 0)
            start = va // 4096 * 4096
            stop = (va + relro["p_memsz"]) // 4096 * 4096
            require((int(at), int(count)) == (start, stop - start), (case.name, event))


def compare(root: Path, case: Scenario, saved: Report, lean: bool) -> Report:
    files = owners.inputs(root, case)
    directory = root / case.name
    trace = directory / "trace"
    require(
        json.loads((trace / "capture.json").read_bytes())["case"] == case.name,
        case.name,
    )
    row = replay(trace)
    require(same(files, saved["files"]) and same(row, saved["trace"]), case.name)
    require(
        row["selected"] == case.selected and row["exit"] == saved["normal"], case.name
    )
    ranges(root, case, row)
    # Ordinary client and word probe are separate, untraced processes.
    direct = owners.trace(directory / "client.log", case, files)
    require(direct == owners.trace(directory / "probe.log", case, files), case.name)
    roles = {
        LEFT: "left",
        RIGHT: "right",
        "before": "extra",
        "client": "client",
        case.selected: "owner",
    }
    expected = [
        f"bind {sym} {roles[provider]}" for _, sym, provider in direct["bindings"]
    ]
    events = row["events"]
    require([e for e in events if e.startswith("bind ")] == expected, case.name)
    require(
        [e for e in events if e.startswith("begin ")]
        == ["begin " + roles[k] for k in direct["relocation_order"]],
        case.name,
    )
    raw = (directory / "probe.bin").read_bytes()
    stop = direct["failure"] or "ready"
    values = []
    if stop == "ready":
        values = list(struct.unpack("<II", raw))
        winners = [binding[2] for binding in reversed(direct["bindings"][:2])]
        require(
            values == [files[k]["values"][i] for i, k in enumerate(winners)], case.name
        )
        require(
            saved["probe"] == 0 and (16 * values[0] + values[1]) % 256 == row["exit"],
            case.name,
        )
    else:
        require(not raw and saved["probe"] == row["exit"], case.name)
    ops, calls = tape(trace)
    n = {"dependency": 0, "version": 0, "missingPeer": 2, "missingSlot": 3}.get(
        stop, 8 if case.before else 6
    )
    choices = 1 if not n else 4 if n == 8 else 2
    report = dict(calls=calls, values=values, stop=stop, stores=n, histories=choices)
    if lean:
        actual = inspect(root, case, row, ops)
        require(same(report, actual), (case.name, report, actual))
    return dict(**report, **row)


def check(root: Path, lean: bool) -> Report:
    receipt = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    require(same(receipt["host"], owners.host(root)), root)
    require(
        receipt["standard"] == root.name
        and receipt["cases"].keys() == SCENARIOS.keys(),
        root,
    )
    require(
        {p.parent.parent.name for p in root.glob("*/trace/capture.json")}
        == SCENARIOS.keys(),
        root,
    )
    return {
        k: compare(root, c, receipt["cases"][k], lean) for k, c in SCENARIOS.items()
    }


def summary(runs: Report) -> Report:
    totals: Counter[str] = Counter()
    patterns = set()
    for cases in runs.values():
        for row in cases.values():
            totals.update(["traces", row["stop"]])
            totals.update(e.split()[0] for e in row["events"])
            totals["model_stores"] += row["stores"]
            patterns.add(
                tuple(
                    " ".join(e.split()[:2]) if e.startswith("seal ") else e
                    for e in row["events"]
                )
            )
    totals["distinct_patterns"] = len(patterns)
    return dict(totals)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    for p in root.rglob("*"):
        require(not p.is_symlink() and (p.is_dir() or p.is_file()), p)
    runs = {lang: check(root / lang, not args.native_only) for lang in ("c17", "c++17")}
    totals = summary(runs)
    write_json(
        args.out, dict(checked_lean=not args.native_only, totals=totals, runs=runs)
    )
    print(root, totals)


if __name__ == "__main__":
    main()
