# SPDX-License-Identifier: Apache-2.0
"""Normalize the single-process glibc owner fixture trace.

The stderr stream supplies loader records. Successful write/writev counts
locate protection calls in that stream, without parsing abbreviated iovecs.
Only the observed fixture events are exported, in their original order.
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import PurePosixPath
from typing import Any

from .live_tables import require
from .owner_reads import BEFORE, LEFT, RIGHT, SHARED, Scenario

Seal = tuple[int, int]
Record = str | Seal
SIZES = {"left": 8192, "right": 8192, "owner": 16384, "extra": 16384}


def merge(log: bytes, trace: bytes, status: int) -> tuple[deque[Record], str]:
    require(type(status) is int and 0 <= status < 256, status)
    require(log.endswith(b"\n") and trace.endswith(b"\n"), "incomplete trace")
    records: deque[Record] = deque()
    start = end = 0
    pid = terminal = None
    for line in trace.decode("ascii").splitlines():
        require(terminal is None, "records after exit")
        if m := re.fullmatch(r"writev?\(2, .+\)\s+= ([1-9]\d*)", line):
            end += int(m[1])
            require(end <= len(log), "write past end of loader log")
            continue
        require(end == 0 or log[end - 1] == 10, "syscall inside loader line")
        for raw in log[start:end].decode("utf-8").splitlines():
            if prefix := re.match(r" *([0-9]+):\t", raw):
                pid = pid or prefix[1]
                require(pid == prefix[1], "mixed process IDs")
                raw = raw[prefix.end() :].lstrip()
            if raw:
                records.append(raw)
        start = end
        if m := re.fullmatch(
            r"mprotect\((0x[0-9a-f]+), (\d+), PROT_READ\)\s+= 0", line
        ):
            address, size = int(m[1], 16), int(m[2])
            require(
                address > 0 and size > 0 and address % 4096 == size % 4096 == 0, line
            )
            records.append((address, size))
        elif m := re.fullmatch(r"(exit|exit_group)\((\d+)\)\s+= \?", line):
            require(int(m[2]) % 256 == status, (line, status))
            terminal = m[1]
        else:
            raise ValueError(f"unexpected syscall record: {line}")
    require(
        terminal is not None and end == len(log) and pid is not None,
        "incomplete stderr or exit",
    )
    return records, terminal


def take(rows: deque[Record], pattern: str) -> re.Match[str]:
    item = rows.popleft() if rows else None
    match = re.fullmatch(pattern, item) if isinstance(item, str) else None
    if match is None:
        raise ValueError(f"expected {pattern}, got {item}")
    return match


def starts(rows: deque[Record], *prefix: str) -> bool:
    return bool(rows and isinstance(rows[0], str) and rows[0].startswith(prefix))


def maps(
    spec: Scenario, rows: deque[Record]
) -> tuple[dict[str, int], dict[str, str], str | None]:
    while starts(rows, "binding file linux-vdso.so.1 [0] to linux-vdso.so.1 [0]:"):
        rows.popleft()
    # Interpret the original temporary directory as text even after a move.
    require(bool(rows) and isinstance(rows[0], str), "missing initial load")
    first = re.fullmatch(r"file=.+ \[0\];\s+needed by (/.+)/client \[0\]", rows[0])
    if not first:
        raise ValueError(f"expected dependency request, got {rows[0]}")
    root = PurePosixPath(first[1])
    names = {
        "client": str(root / "client"),
        "left": str(root / LEFT),
        "right": str(root / RIGHT),
    }
    dirs = {str(root / spec.name / k / SHARED): k for k in spec.order}
    if spec.before:
        names["extra"] = str(root / "preload" / spec.before / BEFORE)
    bases = dict.fromkeys(SIZES, 0)
    selected = None
    order = (["extra"] if spec.before else []) + ["left", "right", "owner"]
    sonames = {"left": LEFT, "right": RIGHT, "owner": SHARED}
    for obj in order:
        file = names[obj] if obj == "extra" else sonames[obj]
        parent = names["left" if obj == "owner" else "client"]
        token = re.escape(file)
        take(rows, rf"file={token} \[0\];\s+needed by {re.escape(parent)} \[0\]")
        if obj != "extra":
            take(rows, rf"find library={token} \[0\]; searching")
            attempts = []
            while starts(rows, "search path=", "search cache=", "trying file="):
                line = rows.popleft()
                if isinstance(line, str) and line.startswith("trying file="):
                    attempts.append(line.removeprefix("trying file="))
            require(bool(attempts), obj)
            if obj == "owner":
                tried = [dirs[p] for p in attempts if p in dirs]
                if not starts(rows, "file="):
                    require(tried == list(spec.order), tried)
                    break
                selected = dirs.get(attempts[-1])
                require(
                    selected is not None
                    and tried == list(spec.order[: spec.order.index(selected) + 1]),
                    tried,
                )
                names["owner"] = attempts[-1]
            require(attempts[-1] == names[obj], (obj, attempts[-1]))
        take(rows, rf"file={token} \[0\];\s+generating link map")
        m = take(
            rows, r"dynamic: (0x[0-9a-f]+)\s+base: (0x[0-9a-f]+)\s+size: (0x[0-9a-f]+)"
        )
        dyn, base, size = (int(x, 16) for x in m.groups())
        m = take(rows, r"entry: (0x[0-9a-f]+)\s+phdr: (0x[0-9a-f]+)\s+phnum:\s+(\d+)")
        require(
            int(m[1], 16) == base and int(m[2], 16) == base + 64 and int(m[3]) > 0, obj
        )
        require(
            size == SIZES[obj]
            and base >= 0x402000
            and base % 4096 == 0
            and base + size <= 2**47,
            obj,
        )
        require(base <= dyn < base + size, (obj, dyn))
        for role, other in bases.items():
            require(base + size <= other or other + SIZES[role] <= base, (obj, role))
        bases[obj] = base
    require(selected == spec.selected, (spec.name, selected))
    return bases, names, selected


def target(bases: dict[str, int], seal: Seal) -> str | None:
    address, length = seal
    for obj, base in {"client": 0x400000, **bases}.items():
        if not base:
            continue
        limit = base + SIZES.get(obj, 8192)
        if base < address + length and address < limit:
            require(
                base <= address and address + length <= limit,
                ("partial overlap", obj, seal),
            )
            return obj
    return None


def normalize(spec: Scenario, log: bytes, trace: bytes, status: int) -> dict[str, Any]:
    rows, terminal = merge(log, trace, status)
    bases, names, selected = maps(spec, rows)
    roles = {path: obj for obj, path in names.items()}
    events: list[str] = []

    def role(path: str) -> str:
        require(path in roles, f"unrecognized loader path: {path}")
        return roles[path]

    def finish(code: int | None = None) -> dict[str, Any]:
        require(not rows, f"unconsumed records: {list(rows)[:2]}")
        require(
            (terminal == "exit" and code is None)
            or (terminal == "exit_group" and status == code),
            (terminal, status, code),
        )
        return dict(selected=selected, bases=bases, events=events, exit=status)

    app = names["client"]
    if selected is None:
        take(
            rows,
            re.escape(
                f"{app}: error while loading shared libraries: {SHARED}: cannot open shared object file: No such file or directory"
            ),
        )
        events.append("absent")
        return finish(127)

    checks = set()
    rejected = False
    while starts(rows, "checking for version "):
        m = take(
            rows,
            r"checking for version `TAG_1\.0' in file (.+) \[0\] required by file (.+) \[0\]",
        )
        provider, requester = role(m[1]), role(m[2])
        pair = (requester, provider)
        require(pair not in checks, pair)
        checks.add(pair)
        events.append(f"check {requester} {provider}")
        if starts(rows, m[1] + ": error: version lookup error:"):
            message = f"version `TAG_1.0' not found (required by {m[2]})"
            take(
                rows,
                re.escape(
                    f"{m[1]}: error: version lookup error: {message} (continued)"
                ),
            )
            take(rows, re.escape(f"{app}: {m[1]}: {message}"))
            events.append(f"reject {requester}")
            rejected = True
    require(
        checks
        == {
            ("client", "right"),
            ("client", "left"),
            ("right", "owner"),
            ("left", "owner"),
        },
        checks,
    )
    if rejected:
        return finish(1)

    sealed = set()
    while starts(rows, "relocation processing: "):
        path = take(rows, r"relocation processing: (.+)")[1]
        obj = role(path)
        require(obj not in sealed, obj)
        events.append(f"begin {obj}")
        required = {
            "left": ["slot"],
            "right": ["peer"],
            "client": ["read_a", "read_b"],
        }.get(obj, [])
        for name in required:
            if starts(rows, path + ": error: symbol lookup error:"):
                require(obj in ("left", "right"), obj)
                message = f"undefined symbol: {name}, version TAG_1.0"
                take(
                    rows,
                    re.escape(f"{path}: error: symbol lookup error: {message} (fatal)"),
                )
                take(rows, re.escape(f"{app}: symbol lookup error: {path}: {message}"))
                events.append(f"missing {name}")
                return finish(127)
            binding = take(
                rows,
                r"binding file (.+) \[0\] to (.+) \[0\]: normal symbol `(\w+)' \[TAG_1\.0\]",
            )
            winner = role(binding[2])
            require(binding[1] == path and binding[3] == name, binding[0])
            eligible = {"read_a": {"left"}, "read_b": {"right"}}.get(
                name, {"owner", "extra"}
            )
            require(winner in eligible, binding[0])
            events.append(f"bind {name} {winner}")
        seal = rows.popleft() if rows else None
        require(isinstance(seal, tuple) and target(bases, seal) == obj, (obj, seal))
        events.append(f"seal {obj} {seal[0]} {seal[1]}")
        sealed.add(obj)

    require(sealed == names.keys(), sealed)
    # One final PROT_READ may cover the loader itself, outside every
    # selected image. Its address is not a fixture protection.
    if rows and isinstance(rows[0], tuple):
        require(target(bases, rows.popleft()) is None, "unexpected fixture protection")
    while starts(rows, "calling init: "):
        require(take(rows, r"calling init: (.+)")[1] in roles, "unexpected initializer")
    return finish()
