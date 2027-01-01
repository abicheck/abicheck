# SPDX-License-Identifier: Apache-2.0
"""Challenge the Lean discovery verifier with altered copies of saved evidence.

python -B -m formal.experiments.discover_negative /tmp/discovery/c17

Only the Lean evidence reader runs. Preserve the original normalized events,
exit, placements and operation tape throughout.
"""

from __future__ import annotations

import argparse
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

from .discover_compare import inspect
from .live_tables import require
from .seal_compare import tape
from .seal_native import SCENARIOS, replay


def prefixes(name: str, raw: bytes) -> Iterator[tuple[str, bytes]]:
    """Change only discovery bytes. Keep the suffix and its exact offset."""
    rows = raw.splitlines(keepends=True)
    limit = next(
        i
        for i, s in enumerate(rows)
        if b"checking for version" in s or b": error while loading" in s
    )
    head = b"".join(rows[:limit])
    tail = b"".join(rows[limit:])

    def edit(a: bytes, b: bytes) -> bytes:
        return head.replace(a, b, 1) + tail

    if name == "rescueBoth":
        yield "vdso", edit(b"LINUX_2.6", b"LINUX_2.7")
        yield "preload", edit(b"/beforeBoth/", b"/beforeNone/")
        yield "untried path", edit(b"/rescueBoth/late/", b"/rescueBoth/miss/")
        yield "requester", edit(b"/libleft.so.1 [0]\n", b"/libpeer.so.1 [0]\n")
        i = next(i for i, s in enumerate(rows) if b"trying file=" in s)
        a, b = rows[i : i + 2]
        yield "swapped attempts", edit(a + b, b + a)
        yield "skipped attempt", edit(b, a)
    elif name == "reversed":
        path = next(s for s in rows if b" search path=" in s)
        wrong = re.sub(
            rb"/reversed/(early|late)",
            lambda m: b"/reversed/early" if m[1] == b"late" else b"/reversed/late",
            path,
        )
        yield "directory order", edit(path, wrong)
    elif name == "fallback":
        # Move the real hit immediately after the failed early candidate.
        i = next(i for i, s in enumerate(rows) if b"/early/libshared.so.1\n" in s) + 1
        j = (
            next(
                i
                for i, s in enumerate(rows)
                if b"file=libshared.so.1 [0];  generating" in s
            )
            - 1
        )
        yield (
            "premature hit",
            b"".join(rows[:i] + rows[j:limit] + rows[i:j] + rows[limit:]),
        )
    elif name == "boundary":
        owner = head[head.index(b"file=libshared.so.1 [0];  generating") :]
        for field in (b"dynamic", b"base", b"size", b"entry", b"phdr", b"phnum"):
            m = re.search(field + rb": +(0x[0-9a-f]+|[0-9]+)", owner)
            require(m is not None, field)
            x = int(m[1], 0)
            # Make the boundary map look like an ordinary owner.
            y = (
                x - 16
                if field == b"dynamic"
                else x + (1 if field == b"phnum" else 4096)
            )
            word = str(y).encode() if field == b"phnum" else f"0x{y:016x}".encode()
            yield (
                field.decode(),
                edit(owner, owner[: m.start(1)] + word + owner[m.end(1) :]),
            )
    elif name == "absent":
        yield "cache", edit(b"/etc/ld.so.cache", b"/opt/ld.so.cache")
        yield (
            "system directory",
            edit(b"/usr/lib/x86_64-linux-gnu/", b"/opt/lib/x86_64-linux-gnu/"),
        )
        yield (
            "last attempt",
            edit(b"=/usr/lib/libshared.so.1\n", b"=/usr/lib/libshadow.so.1\n"),
        )


def syscalls(name: str, raw: bytes) -> Iterator[tuple[str, bytes]]:
    """Preserve all writes, protections and exit. Change only file activity."""
    if name == "absent":
        yield "cache open", raw.replace(b"/etc/ld.so.cache", b"/opt/ld.so.cache", 1)
        return
    if name != "rescueBoth":
        return
    rows = raw.splitlines(keepends=True)
    a, b = [i for i, line in enumerate(rows) if b"/glibc-hwcaps/" in line][:2]
    swapped = rows.copy()
    swapped[a], swapped[b] = rows[b], rows[a]
    yield "swapped opens", b"".join(swapped)
    yield "omitted open", raw.replace(rows[b], b"", 1)
    yield "early success", raw.replace(rows[a], rows[a].split(b" = ")[0] + b" = 3\n", 1)
    i = next(i for i, s in enumerate(rows) if s.startswith(b"mmap(NULL, 16384,"))
    # Leave both projections intact, altering only their interleaving.
    for label, start, length in (("early open", a, 1), ("late map message", i, 2)):
        moved = rows.copy()
        write = moved.pop(start - 1)
        require(write.startswith(b"write"), label)
        moved.insert(start - 1 + length, write)
        yield label, b"".join(moved)
    first = rows[i]
    addr = first.split(b" = ")[1].strip()
    shifted = hex(int(addr, 16) + 4096).encode()
    yield "mmap base", raw.replace(first, first.replace(addr, shifted), 1)
    for label, old, new in (
        ("mmap size", b"mmap(NULL, 16384,", b"mmap(NULL, 12288,"),
        (
            "offset",
            b"MAP_FIXED|MAP_DENYWRITE, 3, 0)",
            b"MAP_FIXED|MAP_DENYWRITE, 3, 0x1000)",
        ),
        ("read only", b"12288, PROT_READ|PROT_WRITE,", b"12288, PROT_READ,"),
        ("reader execute", b"8192, PROT_READ|PROT_EXEC,", b"8192, PROT_READ,"),
        ("wrong close", b"close(3)", b"close(4)"),
    ):
        yield label, raw.replace(old, new, 1)


def accounting(name: str, raw: bytes) -> Iterator[tuple[str, bytes]]:
    """Keep loader.log unchanged. Require complete, consistent syscall evidence."""
    if name == "absent":
        # The cache itself is not a selected image. Its rounded range
        # must still be completely outside the reserved addresses.
        yield (
            "cache overlap",
            re.sub(
                rb"(MAP_PRIVATE, 3, 0\) = )0x[0-9a-f]+", rb"\g<1>0x400000", raw, count=1
            ),
        )
        yield "wrong failure", raw.replace(b"exit_group(127)", b"exit_group(1)")
        return
    if name != "rescueBoth":
        return
    yield (
        "anonymous overlap",
        re.sub(
            rb"(MAP_ANONYMOUS, -1, 0\) = )0x[0-9a-f]+", rb"\g<1>0x400000", raw, count=1
        ),
    )
    yield "omitted exit", raw[: raw.rindex(b"exit(")]
    yield "wrong exit", raw.replace(b"exit(379)", b"exit(378)")
    yield "same low byte", raw.replace(b"exit(379)", b"exit(123)")
    yield "group exit", raw.replace(b"exit(379)", b"exit_group(123)")
    yield "wrong stream", raw.replace(b"writev(2,", b"writev(1,", 1)
    yield "empty write", re.sub(rb"(writev[^\n]+ = )\d+", rb"\g<1>0", raw, count=1)
    yield "wrong protection", raw.replace(b"mprotect(0x401000", b"mprotect(0x400000")
    yield (
        "failed protection",
        re.sub(rb"(mprotect[^\n]+ = )0", rb"\g<1>-1", raw, count=1),
    )
    yield "unknown unmapping", b"munmap(0x400000, 4096) = 0\n" + raw
    yield "trailing record", raw + b"close(3) = 0\n"


def controls(root: Path) -> int:
    count = 0
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / root.resolve().name
        shutil.copytree(root, copy)
        for name in ("rescueBoth", "reversed", "fallback", "boundary", "absent"):
            case = SCENARIOS[name]
            trace = copy / name / "trace"
            row = replay(trace)
            ops, _ = tape(trace)
            inspect(copy, case, row, ops)
            for log, variants in (
                (trace / "loader.log", prefixes),
                (trace / "discovery.log", syscalls),
                (trace / "discovery.log", accounting),
            ):
                raw = log.read_bytes()
                for label, changed in variants(name, raw):
                    require(changed != raw, label)
                    if variants is prefixes:
                        require(len(changed) == len(raw), label)
                    log.write_bytes(changed)
                    try:
                        inspect(copy, case, row, ops, reject=True)
                    except ValueError as exc:
                        raise ValueError((name, label)) from exc
                    count += 1
                log.write_bytes(raw)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(f"{args.root}: rejected {controls(args.root)} altered receipts")
