# SPDX-License-Identifier: Apache-2.0
"""Replay retained-object receipts without executing any archived ELF.

python -B -m formal.experiments.origin_compare /tmp/origin --out /tmp/checked.json --negative

The input can also be a single c17 or c++17 directory. Paths from the
original diagnostics are strings for comparison only. The manifest hashes
detect archive inconsistencies, not the substitution of a complete archive.
Lean checks the proposed normalization against the annotated trace.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .data_relocation import LEFT, RIGHT, SHARED, write_json
from .discover_pairs import SELECTED, offsets
from .live_compare import inputs
from .live_tables import require
from .needed_graph import identity
from .origin_native import ALL_VARIANTS, CASES, FDS, SEALS, annotations
from .phase_compare import same, unique
from .seal_compare import Report, compare, summary, tape

TAG = re.compile(rb"3</memfd:abicheck-([0-9]+)>\(deleted\)")
Slot = tuple[int, int, Path | str]
REFUSALS = {"version", "missingPeer", "missingSlot"}
BYTE_LABELS = {f"{word}{i}" for word in "ab" for i in range(4)}


def read(path: Path) -> Report:
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def losses(stop: str, values: list[int], status: int) -> Report:
    """Compare the independent word probe and process status with (7, 11) and 123."""
    if stop != "ready":
        require(stop in REFUSALS and not values, (stop, values))
        return dict(pair_loss=[stop], exit_loss=[stop])
    exit_loss = ["combined"] if status != 123 else []
    for label, old, new in zip("ab", (7, 11), values, strict=True):
        before, after = old.to_bytes(4, "little"), new.to_bytes(4, "little")
        for i, (x, y) in enumerate(zip(before, after, strict=True)):
            if x != y:
                return dict(pair_loss=[f"{label}{i}"], exit_loss=exit_loss)
    return dict(pair_loss=[], exit_loss=exit_loss)


def plain_trace(raw: bytes, pipe: int) -> bytes:
    """Undo strace -y decorations in the four affected call positions."""
    text = raw.replace(b"openat(AT_FDCWD</>, ", b"openat(AT_FDCWD, ")
    text = text.replace(f"writev(2<pipe:[{pipe}]>, ".encode(), b"writev(2, ")
    text = TAG.sub(b"3", text)
    return re.sub(rb"(?m)^close\(3\) += 0$", b"close(3)".ljust(40) + b"= 0", text)


@dataclass(frozen=True)
class Receipt:
    raw: Path
    pipe: int
    slots: tuple[Slot, ...]
    files: tuple[Path | str, ...]
    tail: tuple[str, ...]

    def check(self, mode: str, expected: Report | None) -> None:
        args = [
            mode,
            self.raw,
            str(self.pipe),
            *(str(item) for slot in self.slots for item in slot),
            *self.files,
            *self.tail,
        ]
        proc = subprocess.run(
            ["lake", "env", "lean", "--run", "OriginInspect.lean", "--", *args],
            cwd=Path(__file__).resolve().parents[1] / "lean",
            env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if expected is None:
            require(
                proc.returncode == 1 and proc.stderr.strip() == "receipt rejected",
                (self.raw, mode, proc.returncode, proc.stdout, proc.stderr),
            )
            return
        require(proc.returncode == 0, (self.raw, mode, proc.stderr, proc.stdout))
        actual = json.loads(proc.stdout, object_pairs_hook=unique)
        require(same(actual, expected), (self.raw, mode, expected, actual))


def prepare(root: Path, tmp: Path) -> tuple[Receipt, Report, Report]:
    label = root.name
    case = CASES[label]
    selected = case.selected
    if selected is None:
        raise ValueError("required data DSO missing")
    manifest = read(root / "manifest.json")
    trace = root / case.name / "trace"
    meta = read(trace / "capture.json")
    require(
        manifest["label"] == label
        and manifest["standard"] == root.parent.name
        and manifest["case"] == case.name == meta["case"],
        root,
    )
    for name in ("client", "probe"):
        require(identity(root / name) == manifest[f"{name}_sha256"], root / name)
    for name in ("origin", "loader", "syscalls"):
        require(identity(trace / f"{name}.log") == meta[f"{name}_sha256"], (root, name))
    paths = inputs(root, case)
    by_role = {
        {LEFT: "left", RIGHT: "right"}.get(k, k): p
        for k, p in paths.items()
        if k != "client"
    }
    handles = manifest["handles"]
    require(handles.keys() == by_role.keys(), root)
    for k, path in by_role.items():
        h = handles[k]
        require(
            h["path"] == str(path.relative_to(root))
            and h["fd"] == FDS[k]
            and h["seals"] == SEALS
            and h["size"] == path.stat().st_size
            and type(h["id"]) is int
            and 0 <= h["id"] < 2**63
            and h["sha256"] == identity(path),
            path,
        )
    require(len({h["id"] for h in handles.values()}) == len(handles), root)
    require(
        len({(h["device"], h["inode"]) for h in handles.values()}) == len(handles), root
    )

    row = compare(root, case, manifest, False)
    require(
        manifest.get("stop", row["stop"]) == row["stop"]
        and same(row["values"], manifest["values"]),
        root,
    )
    origin = trace / "origin.log"
    raw = origin.read_bytes()
    projected, pipe = annotations(raw, Path(manifest["root"]), case, handles)
    require(
        projected == (trace / "syscalls.log").read_bytes() and pipe == meta["pipe"],
        root,
    )
    normalized = tmp / "discovery.log"
    normalized.write_bytes(plain_trace(raw, pipe))
    log = trace / "loader.log"
    data = log.read_bytes()
    pid = re.match(rb" *([0-9]+):\t", data)
    head = re.search(rb"(?m)^ *[0-9]+:\tchecking for version ", data)
    if pid is None or head is None:
        raise ValueError(f"missing discovery prefix in {log}")

    roles = (["before"] if case.before else []) + ["left", "right", selected]
    winner = case.order.index(selected)
    expected = dict(
        keys=[handles[k]["id"] for k in roles],
        winner=winner,
        preload=bool(case.before),
        stop=row["stop"],
        values=row["values"],
        **losses(row["stop"], row["values"], row["exit"]),
        attempts=list(range(winner + 1)),
        ops=tape(trace)[0],
        file_ops=sum(
            line.startswith((b"openat(", b"mmap(", b"close("))
            and b"MAP_ANONYMOUS" not in line
            for line in raw.splitlines()
        ),
        prefix_bytes=head.start(),
    )
    slots = tuple(
        (handles[k]["id"], handles[k]["seals"], by_role[k])
        if k in handles
        else (0, 0, "-")
        for k in ("left", "right", selected, "before")
    )
    files = tuple(
        paths.get(k, "-") for k in ("client", LEFT, RIGHT, *case.order, "before")
    )
    b = row["bases"]
    tail = (
        str(b["left"]),
        str(b["right"]),
        str(b["owner"]),
        str(b["extra"] or 0x40A000),
        str(log),
        str(normalized),
        manifest["root"],
        case.name,
        case.order[0],
        case.before or "-",
        pid[1].decode("ascii"),
        str(row["exit"]),
        *row["events"],
    )
    return Receipt(origin, pipe, slots, files, tail), expected, row


View = tuple[int, bool, tuple[str, ...]]


def catalog() -> set[View]:
    """SealAtlas.encode and DiscoverKinds.hits restricted to a selected owner."""
    start = ("check client right", "check client left", "check left owner")
    enter = (*start, "check right owner", "begin owner", "seal owner", "begin right")
    app = ("begin client", "bind read_a left", "bind read_b right", "seal client")
    views: set[View] = set()
    for winner in (0, 1):
        for pre in (False, True):
            views.add(
                (
                    winner,
                    pre,
                    (*start, "reject left", "check right owner", "reject right"),
                )
            )
            views.add((winner, pre, (*enter, "missing peer")))
            providers = ("owner", "extra") if pre else ("owner",)
            prior = ("begin extra", "seal extra") if pre else ()
            for peer in providers:
                second = (*enter, f"bind peer {peer}", "seal right", "begin left")
                views.add((winner, pre, (*second, "missing slot")))
                for slot in providers:
                    marks = (*second, f"bind slot {slot}", "seal left", *prior, *app)
                    views.add((winner, pre, marks))
    return views


def coverage(reports: Report, rows: Report) -> Report:
    """Compare the actual ordered marks, not only their cardinality."""
    found: dict[View, list[str]] = {}
    for label, report in reports.items():
        marks = tuple(
            " ".join(e.split()[:2]) if e.startswith("seal ") else e
            for e in rows[label]["events"]
        )
        view = (report["winner"], report["preload"], marks)
        found.setdefault(view, []).append(label)
    expected = catalog()
    require(
        len(expected) == 24 and found.keys() == expected,
        ("missing", expected - found.keys(), "unexpected", found.keys() - expected),
    )
    views = [
        dict(winner=d, preload=pre, marks=events, labels=labels)
        for (d, pre, events), labels in sorted(found.items())
    ]
    objects = sum(len(r["keys"]) for r in reports.values())
    ops = sum(r["file_ops"] for r in reports.values())
    counts = summary({"observed": rows})
    for name, labels in (
        ("pair", REFUSALS | BYTE_LABELS),
        ("exit", REFUSALS | {"combined"}),
    ):
        field = f"{name}_loss"
        counts[field] = dict(Counter(k for row in reports.values() for k in row[field]))
        require(counts[field].keys() == labels, (field, counts[field]))
        counts[f"{name}_kept"] = sum(not row[field] for row in reports.values())
    for label in BYTE_LABELS:
        require(reports[label]["pair_loss"] == [label], label)
    counts.update(
        views=len(views),
        objects=objects,
        maps=2 * objects,
        opens=ops - 3 * objects,
        misses=ops - 4 * objects,
        file_ops=ops,
    )
    return dict(views=views, counts=counts)


def controls(run: Receipt, expected: Report, stale: Path, tmp: Path) -> Report:
    """One stale ordinary provider and one intact retained image share a trace."""
    left, right, owner, extra = run.slots
    require(run.files[3] == owner[2] and expected["values"] == [7, 11], run.files)
    swapped = replace(run, files=(*run.files[:3], stale, *run.files[4:]))
    alternative = dict(expected, values=[6, 27], keys=[], pair_loss=[], exit_loss=[])
    swapped.check("plain", alternative)
    # Deliberately violate acquisition trust: now the alleged retained
    # owner bytes and the proposed provider agree with each other but
    # both describe the post-publication path. The trace alone cannot
    # distinguish this claim from the genuine key-to-bytes assignment.
    forged = replace(swapped, slots=(left, right, (*owner[:2], stale), extra))
    forged.check(
        "sealed", dict(expected, values=[6, 27], **losses("ready", [6, 27], 123))
    )
    raw = run.raw.read_bytes()

    def altered(name: str, content: bytes) -> Receipt:
        require(content != raw, name)
        path = tmp / f"{name}.log"
        path.write_bytes(content)
        return replace(run, raw=path)

    # Keep every label consistent with its own manifest entry for this
    # control. Both objects now claim the same key for different bytes.
    def tag(slot: Slot) -> bytes:
        return f"3</memfd:abicheck-{slot[0]}>(deleted)".encode()

    duplicate = altered("duplicate", raw.replace(tag(right), tag(left)))
    lines = raw.splitlines(keepends=True)
    a, b = [
        i
        for i, line in enumerate(lines)
        if line.startswith(b"mmap(") and tag(left) in line
    ]
    reverse = lines.copy()
    reverse[a], reverse[b] = lines[b], lines[a]
    invalid = {
        "stale_path": swapped,
        "wrong_retained": replace(run, slots=(left, right, (*owner[:2], stale), extra)),
        "missing_seal": replace(
            run,
            slots=(
                left,
                right,
                (owner[0], owner[1] & ~fcntl.F_SEAL_WRITE, owner[2]),
                extra,
            ),
        ),
        "duplicate_key": replace(
            duplicate, slots=(left, (left[0], *right[1:]), owner, extra)
        ),
        "mmap_label": altered(
            "mmap", raw.replace(lines[a], lines[a].replace(tag(left), tag(right)), 1)
        ),
        "close_label": altered(
            "close", raw.replace(b"close(" + tag(left), b"close(" + tag(right), 1)
        ),
        "wrong_pipe": replace(run, pipe=run.pipe + 1),
        "reordered_maps": altered("reordered", b"".join(reverse)),
    }
    for name, test in invalid.items():
        try:
            test.check("sealed", None)
        except ValueError as exc:
            raise ValueError((name, str(exc))) from exc
    return dict(
        stale_plain=alternative["values"],
        forged_inventory=alternative["values"],
        rejected=list(invalid),
    )


def check(root: Path, negative: bool, jobs: int) -> Report:
    require(len(CASES) == 44 and BYTE_LABELS <= ALL_VARIANTS.keys(), root)
    require({p.parent.name for p in root.glob("*/manifest.json")} == CASES.keys(), root)
    for fixed in ("client", "probe", LEFT, RIGHT):
        require(
            len({identity(root / label / fixed) for label in CASES}) == 1, (root, fixed)
        )
    require(offsets(root, ALL_VARIANTS) == [8188, 8192], root)
    stale = root / "old" / "stale" / SHARED
    info = read(root / "old" / "manifest.json")["stale"]
    require(
        info["path"] == str(stale.relative_to(root / "old"))
        and info["replaced"] == "late"
        and info["values"] == [6, 27]
        and identity(stale) == info["sha256"]
        and stale.read_bytes() == (root / "new" / SELECTED).read_bytes(),
        stale,
    )

    def replay(label: str) -> tuple[Report, Report, Report]:
        with TemporaryDirectory() as directory:
            tmp = Path(directory)
            run, expected, row = prepare(root / label, tmp)
            run.check("sealed", expected)
            challenges = (
                controls(run, expected, stale, tmp)
                if negative and label == "old"
                else {}
            )
            return expected, row, challenges

    # Each process reads a disjoint archive and has its own scratch directory.
    # map returns results in label order, so archived JSON is deterministic.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = dict(zip(CASES, pool.map(replay, CASES), strict=True))
    reports = {label: item[0] for label, item in results.items()}
    rows = {label: item[1] for label, item in results.items()}
    return dict(runs=reports, controls=results["old"][2], **coverage(reports, rows))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--negative",
        action="store_true",
        help="also challenge the sealed checker using the old case",
    )
    parser.add_argument(
        "--jobs", type=int, default=2, help="parallel Lean processes (default 2)"
    )
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    root = args.root.resolve(strict=True)
    for p in root.rglob("*"):
        require(not p.is_symlink() and (p.is_file() or p.is_dir()), p)
    dirs = (
        [root]
        if root.name in ("c17", "c++17")
        else [root / k for k in ("c17", "c++17")]
    )
    runs = {d.name: check(d, args.negative, args.jobs) for d in dirs}
    write_json(args.out, runs)
    for name, result in runs.items():
        print(
            root,
            name,
            len(result["runs"]),
            "receipts",
            result["counts"]["views"],
            "views",
            result["counts"]["objects"],
            "objects",
            len(result["controls"].get("rejected", [])),
            "rejections",
        )


if __name__ == "__main__":
    main()
