# SPDX-License-Identifier: Apache-2.0
"""Replay final linked bytes against PhaseInspect without loading the ELF inputs.

python -B -m formal.experiments.phase_compare /tmp/snap-gcc --out /tmp/phase-gcc.json

All inputs are archived files. The comparator checks internal consistency,
not provenance of the archive. Absolute addresses come from the measured
dlpi_addr values. Equality of the final words does not establish store order.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from . import owner_reads as owners
from .data_relocation import write_json
from .live_compare import BOUNDARY, exported, inputs
from .live_tables import require
from .owner_reads import LEFT, RIGHT, Scenario
from .phase_snapshot import ADJUSTED, FLAGS, ROLES, Capture, check_image, decode, digest

Report = dict[str, Any]


def unique(items: list[tuple[str, Any]]) -> Report:
    result = dict(items)
    require(len(items) == len(result), "duplicate JSON key")
    return result


def same(a: Any, b: Any) -> bool:
    # Preserve the distinction between route booleans and integer words.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def normalize(report: Report) -> Report:
    """Order is unobserved, but each complete word must occur exactly once."""
    result = dict(report)
    seen = set()
    for category in ("updates", "writes"):
        words = {}
        for address, value in report[category]:
            require(
                type(address) is int and 0 < address < 2**47 and address % 8 == 0,
                address,
            )
            require(type(value) is int and 0 <= value < 2**64, value)
            require(address not in seen, f"duplicate word at {address:#x}")
            seen.add(address)
            words[address] = value
        result[category] = words
    return result


def placement(images: dict[str, Capture]) -> list[int]:
    # Match the model's reserved spans. Only one of early and late is loaded.
    spans = sorted(
        (image.base, image.base + (8192 if role in ("left", "right") else 16384))
        for role, image in images.items()
        if role != "client"
    )
    end = 0x402000
    unused = None
    for start, limit in spans:
        require(end <= start and limit <= 2**47, spans)
        if unused is None and end + 16384 <= start:
            unused = end
        end = limit
    bases = [images[k].base for k in ("left", "right", "owner")]
    # The CLI also accepts a fourth, unused bias on single-owner inputs.
    extra = images["extra"].base if "extra" in images else (unused or end)
    require(extra + 16384 <= 2**47, extra)
    return [*bases, extra]


def inspect(
    paths: dict[str, Path], bases: list[int], debug: int, snapshot: Path
) -> Report:
    proc = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "PhaseInspect.lean",
            "--",
            *(paths.get(role, "-") for role in ROLES),
            *map(str, bases),
            str(debug),
            snapshot,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if proc.returncode:
        raise ValueError(f"Lean rejected snapshot inputs: {proc.stderr}")
    return json.loads(proc.stdout, object_pairs_hook=unique)


def verify(
    root: Path, case: Scenario, files: Report, row: Report, lean: bool
) -> Report:
    directory = root / case.name
    raw = (directory / "snapshot.bin").read_bytes()
    require(row["snapshot_sha256"] == digest(raw), "snapshot digest")
    debug, images = decode(raw)
    require(0 < debug < 2**47 and debug == row["debug"], "debug pointer")
    require(case.selected is not None, "no selected owner")
    roles = {"client": "client", LEFT: "left", RIGHT: "right", case.selected: "owner"}
    if case.before:
        roles["before"] = "extra"
    require(
        set(roles.values()) == images.keys() == row["objects"].keys(),
        "object inventory",
    )
    bases = placement(images)
    # Derive all input paths from the campaign, never from fields in a receipt.
    paths = {
        roles[key]: path for key, path in inputs(root, case).items() if key in roles
    }
    trace = owners.trace(directory / "client.log", case, files)
    require(
        trace == owners.trace(directory / "probe.log", case, files),
        "different loader traces",
    )
    require(
        trace["failure"] is None and trace["bindings"] == row["bindings"],
        "binding mismatch",
    )
    targets: dict[str, dict[str, int]] = {role: {} for role in images}
    for requester, symbol, winner in trace["bindings"]:
        src = roles[winner]
        targets[roles[requester]][symbol] = images[src].base + exported(
            paths[src], symbol
        )

    updates, writes = [], []
    count = Counter(snapshots=1, objects=len(images))
    for role, image in images.items():
        # Re-parse the ELF and compare complete PT_LOAD content to the binary
        # capture, including all unchanged bytes and dynamic padding.
        obj = check_image(root, paths[role], image, debug, targets[role])
        require(same(obj, row["objects"][role]), f"{role}: inconsistent image receipt")
        count["file_bytes"] += sum(len(data) for data in image.segments.values())
        count["changed_bytes"] += len(obj["changes"])
        updates.extend(
            [image.base + va, new] for _, va, old, new in obj["dynamic"] if old != new
        )
        writes.extend([image.base + va, new] for va, _, new in obj["writes"])

    flags, offsets, values = [], [], []
    for i, role in enumerate(("left", "right")):
        ((_, _, slot),) = row["objects"][role]["writes"]
        (chosen,) = [
            k
            for k in ("owner", "extra")
            if k in images and images[k].base + owners.SLOT + i * 8 == slot
        ]
        owner = images[chosen]
        at = owner.load(slot - owner.base) - owner.base
        flags.append(chosen == "extra")
        offsets.append(at)
        values.append(owner.load(at, 4))
    require(
        (directory / "probe.bin").read_bytes() == struct.pack("<II", *values),
        "probe values",
    )
    outcome = dict(
        values=values, route=flags + offsets, exit=(16 * values[0] + values[1]) % 256
    )
    require(same(outcome, {k: row[k] for k in outcome}), "client observation")
    observed = normalize(dict(**outcome, updates=updates, writes=writes))
    if lean:
        predicted = normalize(inspect(paths, bases, debug, directory / "snapshot.bin"))
        require(same(observed, predicted), (observed, predicted))
    return {**count, "updates": len(updates), "writes": len(writes), **outcome}


def compare(root: Path, std: str, lean: bool) -> Report:
    report = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    require(
        report["standard"] == std
        and report["adjusted"] == {str(k): v for k, v in ADJUSTED.items()},
        "receipt profile",
    )
    require(
        report["columns"]
        == {
            "dynamic": ["tag", "value_va", "old", "new"],
            "writes": ["va", "old", "new"],
            "changes": ["va", "old_byte", "new_byte"],
            "segments": ["va", "filesz"],
        },
        "receipt columns",
    )
    observer = report["observer"]
    require(
        observer["flags"] == FLAGS
        and observer["source_sha256"]
        == digest(Path(__file__).with_name("phase_snapshot.c").read_bytes())
        and observer["sha256"] == digest((root / "snapshot.so").read_bytes()),
        "observer",
    )
    cases = {}
    skipped = {}
    rows = iter(report["cases"])
    for spec in (*owners.CASES, BOUNDARY):
        files = owners.inputs(root, spec)
        failure, _ = owners.expected_link(spec, files)
        if failure:
            skipped[spec.name] = failure
            continue
        row = next(rows, None)
        require(
            row is not None and row["case"] == spec.name, f"{std}: expected {spec.name}"
        )
        try:
            cases[spec.name] = verify(root, spec, files, row, lean)
        except (KeyError, ValueError, struct.error) as exc:
            raise ValueError(f"{std}/{spec.name}: {exc}") from exc
    require(
        next(rows, None) is None and skipped == report["skipped_before_entry"],
        "case inventory",
    )
    require(
        {p.parent.name for p in root.glob("*/snapshot.bin")} == cases.keys(),
        "capture inventory",
    )
    return dict(compiler=report["compiler"], glibc=report["glibc"], cases=cases)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--native-only",
        action="store_true",
        help="validate saved evidence without Lean",
    )
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    for std in ("c17", "c++17"):
        folder = root / std
        require(folder.is_dir() and not folder.is_symlink(), folder)
        for p in folder.rglob("*"):
            require(not p.is_symlink() and (p.is_dir() or p.is_file()), p)
    runs = {s: compare(root / s, s, not args.native_only) for s in ("c17", "c++17")}
    for name, c in runs["c17"]["cases"].items():
        cpp = runs["c++17"]["cases"][name]
        for field in ("values", "route", "exit", "updates", "writes"):
            require(
                same(c[field], cpp[field]), f"{name}: languages disagree on {field}"
            )
    totals = Counter()
    for run in runs.values():
        for row in run["cases"].values():
            totals.update(
                {k: v for k, v in row.items() if k not in ("values", "route", "exit")}
            )
    result = dict(checked_lean=not args.native_only, totals=totals, runs=runs)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.out, result)
    action = "validated" if args.native_only else "matched PhaseInspect"
    print(
        f"{root}: {totals['snapshots']} snapshots {action}, {totals['updates']} dynamic updates, {totals['writes']} relocation words"
    )


if __name__ == "__main__":
    main()
