# SPDX-License-Identifier: Apache-2.0
"""Check saved loader and syscall traces with in-memory negative controls.

python -B -m formal.experiments.seal_controls /tmp/seals/c17

No fixture is executed or edited. Replay verifies the original hashes, then
the altered bytes go directly to the normalizer with the saved exit status.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .live_tables import require
from .seal_log import normalize
from .seal_native import SCENARIOS, replay


def controls(root: Path) -> int:
    def read(name: str) -> tuple[bytes, bytes, int]:
        folder = root / name / "trace"
        original = replay(folder)
        log = (folder / "loader.log").read_bytes()
        trace = (folder / "syscalls.log").read_bytes()
        status = original["exit"]
        require(normalize(SCENARIOS[name], log, trace, status) == original, name)
        return log, trace, status

    def reject(name: str, log: bytes, trace: bytes, status: int, label: str) -> None:
        try:
            normalize(SCENARIOS[name], log, trace, status)
        except ValueError:
            return
        raise ValueError(f"{name}: accepted {label}")

    name = "rescueBoth"
    log, trace, status = read(name)
    lines = trace.splitlines(keepends=True)
    first = next(line for line in lines if line.startswith(b"mprotect("))
    client = next(line for line in lines if line.startswith(b"mprotect(0x401000,"))
    # Keep the stream length constant but remove the newline at the first
    # protection boundary. A writev can contain only part of a loader line.
    end = sum(int(line.rsplit(b"=", 1)[1]) for line in lines[: lines.index(first)])
    require(log[end - 1 : end] == b"\n", "expected a complete loader line")
    bad = {
        "extra stderr byte": (log + b"\n", trace),
        "mid-line protection": (log[: end - 1] + b" " + log[end:], trace),
        "failed protection": (
            log,
            trace.replace(first, first.replace(b"= 0", b"= -1"), 1),
        ),
        "wrong permission": (log, trace.replace(b"PROT_READ", b"PROT_NONE", 1)),
        "missing protection": (log, trace.replace(first, b"", 1)),
        "repeated protection": (log, trace.replace(client, client + client, 1)),
        "partial overlap": (
            log,
            trace.replace(client, client + client.replace(b"4096", b"8192"), 1),
        ),
        "wrong exit": (
            log,
            b"".join(lines[:-1]) + f"exit({status ^ 1}) = ?\n".encode(),
        ),
        "missing exit": (log, b"".join(lines[:-1])),
        "wrong version": (log.replace(b"[TAG_1.0]", b"[TAG_2.0]", 1), trace),
        "wrong requester": (
            log.replace(b"libright.so.1 [0] to", b"libother.so.1 [0] to", 1),
            trace,
        ),
        "wrong owner": (
            log.replace(
                b"libshared.so.1 [0] required", b"libshared.so.2 [0] required", 1
            ),
            trace,
        ),
    }
    for label, (stderr, calls) in bad.items():
        reject(name, stderr, calls, status, label)

    errors = {
        "absent": (b"libraries: libshared.so.1", b"libraries: libshared.so.2"),
        "cannotVersion": (b"TAG_1.0' not found", b"TAG_2.0' not found"),
        "partialPeer": (b"undefined symbol: slot", b"undefined symbol: peer"),
        "partialSlot": (b"undefined symbol: peer", b"undefined symbol: slot"),
    }
    for name, (old, new) in errors.items():
        log, trace, status = read(name)
        reject(name, log.replace(old, new, 1), trace, status, "inconsistent refusal")
    return len(bad) + len(errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(f"{args.root}: rejected {controls(args.root)} altered traces")
