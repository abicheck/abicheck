# SPDX-License-Identifier: Apache-2.0
"""Check discovery and startup on saved ELF files and single-process logs.

Only Lean reads the new trace for its verdict. Python independently checks
the earlier projection and compares it with an ordinary run and word probe.
No archived program is executed. No diagnostic path is opened.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

from . import owner_reads as owners
from .data_relocation import write_json
from .live_compare import inputs
from .live_tables import require
from .owner_reads import LEFT, RIGHT, Scenario
from .phase_compare import same, unique
from .seal_compare import Report, compare, summary, tape
from .seal_native import DISCOVERY


def inspect(
    root: Path, case: Scenario, row: Report, ops: str, *, reject: bool = False
) -> Report:
    paths = inputs(root, case)
    bases = row["bases"]
    placement = [
        bases["left"],
        bases["right"],
        bases["owner"] or 0x406000,
        bases["extra"] or 0x40A000,
    ]
    trace = root / case.name / "trace"
    log = trace / "loader.log"
    data = log.read_bytes()
    pid = re.match(rb" *([0-9]+):\t", data)
    orig = re.search(rb"needed by (/.+)/client \[0\]", data)
    if pid is None or orig is None:
        raise ValueError("missing diagnostic prefix or client path")
    result = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "DiscoverInspect.lean",
            "--",
            *(
                paths.get(k, "-")
                for k in ("client", LEFT, RIGHT, *case.order, "before")
            ),
            *map(str, placement),
            log,
            trace / "discovery.log",
            orig[1].decode(),
            case.name,
            case.order[0],
            case.before or "-",
            pid[1].decode("ascii"),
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
    report = json.loads(result.stdout, object_pairs_hook=unique)
    require(
        report.pop("ops") == ops,
        (case.name, "different write or protection projection"),
    )
    return report


def evidence(root: Path, case: Scenario, row: Report, lean: bool) -> Report:
    trace = root / case.name / "trace"
    raw = (trace / "discovery.log").read_bytes()
    meta = json.loads((trace / "capture.json").read_bytes(), object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == meta["discovery_sha256"], case.name)
    lines = raw.splitlines(keepends=True)
    files = [
        s for s in lines if s.startswith((b"mmap(", b"openat(", b"munmap(", b"close("))
    ]
    require(
        b"".join(s for s in lines if s not in files)
        == (trace / "syscalls.log").read_bytes(),
        case.name,
    )
    opened = [s for s in files if s.startswith(b"openat(")]
    maps = [s for s in files if s.startswith(b"mmap(") and b"MAP_DENYWRITE" in s]
    anon = sum(b"MAP_ANONYMOUS" in s for s in files)
    misses = sum(b"ENOENT" in s for s in opened)
    winner = case.order.index(case.selected) if case.selected else None
    images = 2 + int(case.before is not None) + int(winner is not None)
    cache = int(winner is None)
    require(
        len(maps) == 2 * images and len(opened) == misses + images + cache, case.name
    )
    data = (trace / "loader.log").read_bytes()
    head = re.search(
        rb"(?m)^(?: *[0-9]+:\tchecking for version |/[^\n]+: error while loading shared libraries: )",
        data,
    )
    require(head is not None, case.name)
    expected = dict(
        winner=winner,
        preload=bool(case.before),
        stop=row["stop"],
        values=row["values"],
        attempts=[0] if winner == 0 else [0, 1],
        file_ops=len(files) - anon,
        prefix_bytes=head.start(),
    )
    if lean:
        actual = inspect(root, case, row, tape(trace)[0])
        require(same(expected, actual), (case.name, expected, actual))
    return dict(
        **expected,
        images=images,
        maps=len(maps),
        opens=len(opened),
        misses=misses,
        anonymous=anon,
        cache=cache,
        trace_lines=len(lines),
        log_bytes=len(data),
    )


def check(root: Path, lean: bool) -> Report:
    receipt = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    require(same(receipt["host"], owners.host(root)), root)
    require(
        receipt["standard"] == root.name
        and receipt["cases"].keys() == DISCOVERY.keys(),
        root,
    )
    require(
        {p.parent.parent.name for p in root.glob("*/trace/capture.json")}
        == DISCOVERY.keys(),
        root,
    )
    rows = {}
    for name, case in DISCOVERY.items():
        row = compare(root, case, receipt["cases"][name], False)
        row["discovery"] = evidence(root, case, row, lean)
        rows[name] = row
    return rows


def counts(rows: Report) -> Report:
    result: Counter[str] = Counter()
    patterns = set()
    for row in rows.values():
        d = row["discovery"]
        result.update(
            {
                k: d[k]
                for k in (
                    "file_ops",
                    "prefix_bytes",
                    "images",
                    "maps",
                    "opens",
                    "misses",
                    "anonymous",
                    "cache",
                    "trace_lines",
                    "log_bytes",
                )
            }
        )
        events = tuple(
            " ".join(e.split()[:2]) if e.startswith("seal ") else e
            for e in row["events"]
        )
        patterns.add((d["winner"], d["preload"], events))
    require(len(patterns) == 26, len(patterns))
    return dict(result, views=len(patterns))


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
    by_language = {k: counts(rows) for k, rows in runs.items()}
    totals = summary(runs)
    write_json(
        args.out,
        dict(
            checked_lean=not args.native_only,
            totals=totals,
            discovery=by_language,
            runs=runs,
        ),
    )
    print(root, totals, by_language)


if __name__ == "__main__":
    main()
