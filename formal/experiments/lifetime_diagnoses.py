# SPDX-License-Identifier: Apache-2.0
"""Check last effective byte changes for every same-address pair of probes.

python -B -m formal.experiments.lifetime_diagnoses /tmp/lifetimes --out /tmp/pairs.json

Each row is [first, second, last, cause], using zero-based indices into the
whole event log. Equal endpoints have a null index and a label of "stable"
or "restored" according to the intermediate values. The Python reference reconstructs
intermediate values by backward scans, independent of Lean's forward replay.
No archived code is executed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections import Counter
from itertools import combinations
from pathlib import Path

from .data_relocation import write_json
from .lifetime_compare import LEAN, Report, reference
from .lifetime_native import replay
from .live_tables import require
from .needed_graph import identity
from .phase_compare import same, unique

Row = tuple[int, int, int | None, str]


def predictions(raw: bytes, images: dict[int, bytes]) -> Report:
    timeline: dict[int, list[int | None]] = {}
    report = reference(raw, images, timeline=timeline)
    tags = []
    probes = []
    for i, line in enumerate(raw.decode("ascii").splitlines()):
        tag, addr, *_ = line.split(" ")
        tags.append(tag)
        if tag in ("read", "fault"):
            probes.append((i, int(addr)))

    rows: list[Row] = []
    for (first, addr), (second, other) in combinations(probes, 2):
        if addr != other:
            continue
        values = timeline[addr]
        # Action j transforms boundary j into boundary j+1. A change in
        # provenance alone has no effect on the concrete byte monitor.
        last = None
        for j in range(first + 1, second):
            if values[j] != values[j + 1]:
                last = j
        if values[first] == values[second]:
            rows.append((first, second, None, "stable" if last is None else "restored"))
        else:
            if last is None:
                raise ValueError((first, second, "no change between unequal probes"))
            cause = {
                "map": "fill" if values[last] is None else "replace",
                "write": "fileWrite",
                "store": "privateStore",
                "unmap": "unmap",
            }[tags[last]]
            rows.append((first, second, last, cause))
    counts = Counter(row[3] for row in rows)
    return dict(
        events=report["events"],
        observations=report["observations"],
        counts=dict(sorted(counts.items())),
        total=len(rows),
        changed=len(rows) - counts["stable"] - counts["restored"],
        pairs=rows,
    )


def check(folder: Path) -> Report:
    receipt = json.loads(
        (folder / "receipt.json").read_bytes(), object_pairs_hook=unique
    )
    old, new, log = folder / "old.so", folder / "new.so", folder / "events.log"
    require(
        receipt["events_sha256"] == identity(log)
        and receipt["files_sha256"] == {"old": identity(old), "new": identity(new)},
        folder,
    )
    raw = log.read_bytes()
    images = {1: old.read_bytes(), 2: new.read_bytes()}
    native = replay(raw, images)
    require(
        same(native, {key: receipt[key] for key in native})
        and receipt["lengths"] == [len(data) for data in images.values()],
        folder,
    )
    result = predictions(raw, images)
    run = subprocess.run(
        ["lake", "env", "lean", "--run", "LifetimeDiagnose.lean", "--", old, new, log],
        cwd=LEAN,
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    require(run.returncode == 0, (folder, run.stderr, run.stdout[:200]))
    actual = json.loads(run.stdout)
    expected = result["pairs"]
    require(isinstance(actual, list) and len(actual) == len(expected), folder)
    for i, (a, e) in enumerate(zip(actual, expected)):
        require(same(a, e), (folder, i, a, e))
    return dict(
        **result,
        events_sha256=receipt["events_sha256"],
        files_sha256=receipt["files_sha256"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    runs = {}
    counts: Counter[str] = Counter()
    for compiler in ("gcc", "clang"):
        for std in ("c17", "c++17"):
            name = f"{compiler}/{std}"
            folder = root / name
            require(
                not folder.is_symlink()
                and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()),
                folder,
            )
            result = check(folder)
            runs[name] = result
            counts.update(result["counts"])
            print(name, result["total"], "pairs,", result["counts"])
    total = sum(counts.values())
    print("all", total, "pairs,", dict(counts))
    write_json(args.out, dict(total=total, counts=dict(counts), runs=runs))


if __name__ == "__main__":
    main()
