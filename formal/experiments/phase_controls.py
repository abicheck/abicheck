# SPDX-License-Identifier: Apache-2.0
"""Feed positive and negative capture controls directly to the Lean CLI.

python -B -m formal.experiments.phase_controls /tmp/snap-gcc

Only the saved observer stream is varied, with unchanged ELF inputs,
addresses and client. The archived objects are never executed.
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

from . import owner_reads as owners
from .live_compare import inputs
from .live_tables import require
from .phase_compare import inspect, placement, same
from .phase_snapshot import decode


def changed(data: bytes, at: int) -> bytes:
    result = bytearray(data)
    result[at] ^= 1
    return bytes(result)


def check(root: Path) -> None:
    # One successful two-owner example suffices to exercise all five roles.
    case = next(c for c in owners.CASES if c.name == "splitDifferent")
    paths = inputs(root, case)
    require(case.selected is not None and case.before is not None, case.name)
    fixed = {
        "client": paths["client"],
        "left": paths[owners.LEFT],
        "right": paths[owners.RIGHT],
        "owner": paths[case.selected],
        "extra": paths["before"],
    }
    stream = root / case.name / "snapshot.bin"
    data = stream.read_bytes()
    debug, images = decode(data)
    bases = placement(images)
    normal = inspect(fixed, bases, debug, stream)
    pos = 8
    chunks = []
    while pos < len(data):
        size = struct.unpack_from("<Q", data, pos + 24)[0]
        chunks.append(data[pos : pos + 32 + size])
        pos += 32 + size
    controls = {
        "missing": data[:8] + b"".join(chunks[1:]),
        "duplicate": data + chunks[0],
        "truncated": data[:-1],
        "trailing": data + b"\x00",
        "debug": changed(data, 0),
        "identity": changed(data, 8),
        "bias": changed(data, 16),
        "va": changed(data, 24),
        "first_data_byte": changed(data, 40),
        "last_data_byte": changed(data, -1),
    }
    with TemporaryDirectory() as tmp:
        altered = Path(tmp) / "control.bin"
        altered.write_bytes(data[:8] + b"".join(reversed(chunks)))
        require(same(normal, inspect(fixed, bases, debug, altered)), "segment order")
        for label, payload in controls.items():
            altered.write_bytes(payload)
            try:
                inspect(fixed, bases, debug, altered)
            except ValueError as exc:
                require("unsupported input, mismatched snapshot" in str(exc), str(exc))
            else:
                raise ValueError(f"accepted {label}")
    print(
        f"{root}: accepted reversed segments and rejected {len(controls)} altered streams"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    check(args.root.resolve() / "c17")


if __name__ == "__main__":
    main()
