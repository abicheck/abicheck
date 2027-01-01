# SPDX-License-Identifier: Apache-2.0
"""Linux file semantics only. No ELF is run and no loader is observed.

python -B -m formal.experiments.discover_rename --pairs /tmp/pairs --out /tmp/rename.json

Compare the same pathname, descriptor number and read-only private mappings
across an atomic replacement of two disposable copies. Link the observed bytes
to archived word probes and Lean predictions without invoking either again.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
import struct
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .data_relocation import write_json
from .discover_pairs import CASE, SELECTED, VARIANTS, offsets
from .live_tables import require
from .needed_graph import identity
from .phase_compare import same, unique
from .seal_compare import Report


def private(fd: int) -> mmap.mmap:
    # Disable Python's duplicate descriptor on versions supporting trackfd.
    flags = {"trackfd": False} if sys.version_info >= (3, 13) else {}
    return mmap.mmap(fd, 0, flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ, **flags)


def publish(old: bytes, new: bytes) -> Report:
    require(old != new and len(old) == len(new), "expected two distinct owners")

    def identify(data: bytes) -> str:
        require(data in (old, new), "unexpected file bytes")
        return "old" if data == old else "new"

    with TemporaryDirectory() as tmp, ExitStack() as mappings:
        path = Path(tmp) / SELECTED.name
        pending = Path(tmp) / "pending"
        path.write_bytes(old)
        pending.write_bytes(new)
        fd = os.open(path, os.O_RDONLY)
        try:
            original = os.fstat(fd)
            first = mappings.enter_context(private(fd))
            require(first[:] == old, "original mapping")
            os.replace(pending, path)
            require(os.path.samestat(original, os.fstat(fd)), "descriptor changed")
            require(not os.path.samestat(original, path.stat()), "replacement missing")
            # The same open object is used even for a new mmap made
            # after publication but before this descriptor is closed.
            retained = mappings.enter_context(private(fd))
            replaced = dict(
                path=identify(path.read_bytes()),
                descriptor=identify(os.pread(fd, len(old) + 1, 0)),
                mapping=identify(first[:]),
                mapped_after_replace=identify(retained[:]),
            )
        finally:
            os.close(fd)
        again = os.open(path, os.O_RDONLY)
        try:
            require(
                again == fd and os.path.samestat(path.stat(), os.fstat(again)),
                "expected descriptor reuse for the new object",
            )
            second = mappings.enter_context(private(again))
            reopened = dict(
                descriptor=identify(os.pread(again, len(new) + 1, 0)),
                first=identify(first[:]),
                second=identify(second[:]),
            )
        finally:
            os.close(again)
        closed = dict(first=identify(first[:]), second=identify(second[:]))
        require(retained[:] == old, "old descriptor mapping after both closes")
        require(
            replaced
            == dict(
                path="new", descriptor="old", mapping="old", mapped_after_replace="old"
            ),
            replaced,
        )
        require(reopened == dict(descriptor="new", first="old", second="new"), reopened)
        require(closed == dict(first="old", second="new"), closed)
        return dict(
            distinct_objects=True,
            reused_number=True,
            after_replace=replaced,
            after_reopen=reopened,
            after_close=closed,
        )


def check(root: Path) -> Report:
    path = root / "checks.json"
    saved = json.loads(path.read_bytes(), object_pairs_hook=unique)
    positions = offsets(root, VARIANTS)
    require(positions == saved["file_offsets"], positions)
    data = {name: (root / name / SELECTED).read_bytes() for name in VARIANTS}
    words = {
        k: [struct.unpack_from("<I", raw, p)[0] for p in positions]
        for k, raw in data.items()
    }
    files = {}
    for label, raw in data.items():
        folder = root / label / CASE.name
        trace = folder / "trace"
        archived = saved["by_trace"][label]
        digest = hashlib.sha256(raw).hexdigest()
        require(
            digest == archived["owner_sha256"]
            and same(archived["lean_by_owner"], words),
            label,
        )
        for log in ("loader", "discovery"):
            require(identity(trace / f"{log}.log") == archived[f"{log}_sha256"], label)
        x, y = words[label]
        argument = (16 * x + y) % (1 << 32)
        require(
            (folder / "probe.bin").read_bytes() == struct.pack("<II", x, y)
            and archived["native_probe"] == [x, y],
            label,
        )
        require(
            archived["exit"] == argument == 123
            and (trace / "discovery.log")
            .read_bytes()
            .splitlines()[-1]
            .startswith(b"exit(123)"),
            label,
        )
        files[label] = dict(sha256=digest, words=[x, y], exit_argument=argument)
    return dict(
        checks_sha256=identity(path),
        file_offsets=positions,
        files=files,
        observations=publish(data["old"], data["new"]),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == "linux", "requires Linux")
    runs = {std: check(args.pairs / std) for std in ("c17", "c++17")}
    write_json(
        args.out,
        dict(
            scope="Linux os.replace and read-only MAP_PRIVATE",
            trackfd_disabled=sys.version_info >= (3, 13),
            runs=runs,
        ),
    )
    print(args.out, "verified both descriptor lifetimes and mappings for C17 and C++17")


if __name__ == "__main__":
    main()
