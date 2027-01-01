# SPDX-License-Identifier: Apache-2.0
"""Compare saved Linux observations with Lean and a backwards provenance scan.

python -B -m formal.experiments.lifetime_compare /tmp/lifetimes --out /tmp/checks.json --negative

Each successful read has a single source. A private page sees the file
as of the page's first store, including versions created before mmap.
Input numbers count all lines from zero. The fault marker is not a byte.
No archived program or library is loaded for execution.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .data_relocation import write_json
from .lifetime_native import PAGE, replay
from .live_tables import require
from .needed_graph import identity
from .phase_compare import same, unique

Report = dict[str, Any]
Event = tuple[str, list[int]]
LEAN = Path(__file__).resolve().parents[1] / "lean"


def inspect(old: Path, new: Path, log: Path, *, reject: bool = False) -> Report:
    run = subprocess.run(
        ["lake", "env", "lean", "--run", "LifetimeInspect.lean", "--", old, new, log],
        cwd=LEAN,
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if reject:
        require(
            run.returncode == 1 and run.stderr.strip() == "receipt rejected",
            (run.returncode, run.stderr, run.stdout[:200]),
        )
        return {}
    require(run.returncode == 0, (run.returncode, run.stderr, run.stdout[:200]))
    return json.loads(run.stdout, object_pairs_hook=unique)


def _index(raw: bytes) -> tuple[list[Event], dict[int, int]]:
    """Resolve each map and file write against the fd at that instant."""
    events: list[Event] = []
    paths: dict[int, int] = {}
    fds: dict[int, int] = {}
    keys: dict[int, int] = {}
    for i, line in enumerate(raw.decode("ascii").splitlines()):
        tag, *fields = line.split(" ")
        a = list(map(int, fields))
        events.append((tag, a))
        if tag == "publish":
            paths[a[0]] = a[1]
        elif tag == "alias":
            paths[a[1]] = paths[a[0]]
        elif tag == "unlink":
            del paths[a[0]]
        elif tag == "acquire":
            fds[a[1]] = paths[a[0]]
        elif tag == "dup":
            fds[a[1]] = fds[a[0]]
        elif tag == "close":
            del fds[a[0]]
        elif tag in ("map", "write"):
            keys[i] = fds[a[0]]

    return events, keys


def _file_source(
    events: list[Event],
    keys: dict[int, int],
    images: dict[int, bytes],
    cutoff: int,
    key: int,
    off: int,
) -> tuple[str, int]:
    for k in reversed(range(cutoff)):
        op, w = events[k]
        if op == "write" and keys[k] == key and w[1] == off:
            return f"i:{k}", w[2]
    return f"f:{key}:{off}", images[key][off]


def _source(
    events: list[Event],
    keys: dict[int, int],
    images: dict[int, bytes],
    index: int,
    addr: int,
) -> tuple[str, int | None]:
    cutoff = index
    for j in reversed(range(index)):
        tag, a = events[j]
        if tag == "store" and a[0] // PAGE == addr // PAGE:
            if a[0] == addr:
                return f"i:{j}", a[1]
            # Continue back to the first private store since installation.
            cutoff = j
        if tag == "unmap" and a[0] <= addr < a[0] + a[1]:
            break
        if tag == "map" and a[1] <= addr < a[1] + a[2]:
            off = a[3] + addr - a[1]
            return _file_source(events, keys, images, cutoff, keys[j], off)
    return "-", None


def reference(
    raw: bytes,
    images: dict[int, bytes],
    *,
    timeline: dict[int, list[int | None]] | None = None,
) -> Report:
    events, keys = _index(raw)
    sources = []
    for i, (tag, a) in enumerate(events):
        if tag in ("read", "fault"):
            name, value = _source(events, keys, images, i, a[0])
            require(value == (a[1] if tag == "read" else None), (i, name, value))
            sources.append(name)
            if timeline is not None and a[0] not in timeline:
                # Entry j is the value after the first j actions, even when
                # this address was not probed at that boundary.
                timeline[a[0]] = [
                    _source(events, keys, images, j, a[0])[1]
                    for j in range(len(events) + 1)
                ]
    return dict(events=len(events), observations=len(sources), sources=sources)


def support(raw: bytes, report: Report) -> Report:
    writes = [
        i
        for i, line in enumerate(raw.splitlines())
        if line.startswith((b"write ", b"store "))
    ]
    files = sorted({s for s in report["sources"] if s.startswith("f:")})
    inputs = sorted({int(s[2:]) for s in report["sources"] if s.startswith("i:")})
    return dict(
        unique_sources=len(files) + len(inputs),
        unique_file_bytes=len(files),
        file_sources=files,
        input_lines=inputs,
        unused_writes=sorted(set(writes) - set(inputs)),
    )


def check(root: Path) -> Report:
    receipt = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    log = root / "events.log"
    old, new = root / "old.so", root / "new.so"
    require(
        receipt["events_sha256"] == identity(log)
        and receipt["files_sha256"] == {"old": identity(old), "new": identity(new)},
        root,
    )
    raw = log.read_bytes()
    images = {1: old.read_bytes(), 2: new.read_bytes()}
    native = replay(raw, images)
    require(
        same(native, {k: receipt[k] for k in native})
        and receipt["lengths"] == [len(data) for data in images.values()],
        root,
    )
    predicted = reference(raw, images)
    require(same(inspect(old, new, log), predicted), root)
    return dict(
        **predicted,
        **support(raw, predicted),
        read_sources=native["read_sources"],
        events_sha256=identity(log),
        files_sha256=receipt["files_sha256"],
    )


def controls(root: Path) -> Report:
    old, new, log = root / "old.so", root / "new.so", root / "events.log"
    raw = log.read_bytes()
    rows = raw.splitlines()

    def first(op: bytes) -> int:
        return next(i for i, row in enumerate(rows) if row.startswith(op + b" "))

    def change(i: int, field: int, value: int) -> bytes:
        tokens = rows[i].split()
        tokens[field] = str(value).encode()
        return b" ".join(tokens)

    read, store, write = map(first, (b"read", b"store", b"write"))
    hole, fault = first(b"unmap"), first(b"fault")
    mapping, dup = first(b"map"), first(b"dup")
    require(
        rows[store + 1] == b"read " + rows[store].split(b" ", 1)[1],
        "unexpected store check",
    )
    # Replace, drop or insert complete lines in a private copy. The original
    # receipt digests deliberately play no role in Lean's accept/reject call.
    bad = {
        "wrong_read": (read, 1, [change(read, -1, int(rows[read].split()[-1]) ^ 1)]),
        "missing_cow": (store, 2, []),
        "missing_unmap": (hole, 1, []),
        "read_hole": (fault, 1, [b"read " + rows[fault].split()[1] + b" 7"]),
        "bad_dup": (dup, 1, [change(dup, 1, 999)]),
        "occupied_fd": (dup, 1, [change(dup, 2, int(rows[dup].split()[1]))]),
        "unaligned_map": (
            mapping,
            1,
            [change(mapping, 2, int(rows[mapping].split()[2]) + 1)],
        ),
        "unaligned_offset": (mapping, 1, [change(mapping, -1, 1)]),
        "write_past_eof": (write, 1, [change(write, 2, old.stat().st_size)]),
        "invalid_byte": (store, 1, [change(store, -1, 256)]),
        "trailing_line": (len(rows), 0, [b"extra"]),
    }
    inspect(new, old, log, reject=True)
    with TemporaryDirectory() as tmp:
        modified = Path(tmp) / "events.log"
        for name, (start, length, replacement) in bad.items():
            modified.write_bytes(
                b"\n".join(rows[:start] + replacement + rows[start + length :]) + b"\n"
            )
            try:
                inspect(old, new, modified, reject=True)
            except ValueError as exc:
                raise ValueError(name) from exc
        images = {1: old.read_bytes(), 2: new.read_bytes()}
        untouched = reference(raw, images)
        alternate = Path(tmp) / "old.so"
        data = bytearray(images[1])
        data[8197] ^= 1
        alternate.write_bytes(data)
        require(
            "f:1:8197" not in untouched["sources"]
            and same(inspect(alternate, new, log), untouched),
            "unobserved initial byte",
        )
        # An immediately superseded write adds an input but no observed source.
        inserted = rows[:write] + [change(write, -1, 99)] + rows[write:]
        extra = b"\n".join(inserted) + b"\n"
        modified.write_bytes(extra)
        expected = reference(extra, images)
        unused = support(extra, expected)["unused_writes"]
        require(
            write in unused and same(inspect(old, new, modified), expected),
            "overwritten input",
        )
    return dict(
        rejected=["swapped_files", *bad],
        accepted=["unread_file_byte", "overwritten_write"],
        unread_offset=8197,
        overwritten_line=write,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    runs = {}
    for compiler in ("gcc", "clang"):
        for std in ("c17", "c++17"):
            name = f"{compiler}/{std}"
            folder = root / name
            require(
                not folder.is_symlink()
                and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()),
                folder,
            )
            run = check(folder)
            runs[name] = run
            print(
                name,
                run["observations"],
                "observations,",
                run["unique_sources"],
                "distinct byte sources",
            )
    result: Report = dict(runs=runs)
    if args.negative:
        result["controls"] = dict(build="gcc/c17", **controls(root / "gcc/c17"))
        print("controls", result["controls"])
    write_json(args.out, result)


if __name__ == "__main__":
    main()
