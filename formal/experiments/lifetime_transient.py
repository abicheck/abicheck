# SPDX-License-Identifier: Apache-2.0
"""Sample hidden intermediate words in fresh, clean Linux private mappings.

python -B -m formal.experiments.lifetime_transient /tmp/native --out /tmp/transient.json

One mapping covers LifetimeGap's observed range directly. The unused first
reservation page is omitted. Addresses and the descriptor are normalized
for replay. Each four-byte change consists of four separate pwrite calls.
No archived code runs. Equal endpoint contents say nothing about timestamps
or other kernel metadata. Visibility here is an observed Linux behavior.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .data_relocation import write_json
from .lifetime_compare import inspect
from .live_tables import require
from .phase_compare import same, unique
from .seal_compare import Report

WORDS = (0, 7, 0xFFFFFFFF, 0xA13C7902)
OFFSET = 8188
LENGTH = 3 * 4096
BASE = 0x401000


def trial(original: bytes, word: int, lean: bool) -> Report:
    saved = original[OFFSET : OFFSET + 4]
    payload = word.to_bytes(4, "little")
    rows = ["publish 1 1", "acquire 1 3", f"map 3 {BASE} {LENGTH} 0"]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "copy"
        path.write_bytes(original)
        fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        try:
            with mmap.mmap(fd, LENGTH, access=mmap.ACCESS_COPY) as mapping:

                def probe() -> int:
                    raw = bytes(mapping[i] for i in range(OFFSET, OFFSET + 4))
                    for i, value in enumerate(raw, OFFSET):
                        rows.append(f"read {BASE + i} {value}")
                    return int.from_bytes(raw, "little")

                def update(data: bytes) -> None:
                    for i, value in enumerate(data, OFFSET):
                        require(os.pwrite(fd, bytes([value]), i) == 1, i)
                        rows.append(f"write 3 {i} {value}")

                # Full file reads via the descriptor are independent of the probes.
                before = os.pread(fd, len(original) + 1, 0)
                first = probe()
                update(payload)
                middle = probe()
                require(os.pread(fd, 4, OFFSET) == payload, word)
                update(saved)
                last = probe()
                after = os.pread(fd, len(original) + 1, 0)
                require(before == original == after, "file restoration")
                require(os.path.samestat(os.fstat(fd), path.stat()), "different object")
        finally:
            os.close(fd)
        require((first, middle, last) == (7, word, 7), (word, first, middle, last))
        if lean:
            log = Path(tmp) / "events.log"
            log.write_text("\n".join(rows) + "\n", encoding="ascii")
            other = Path(tmp) / "empty"
            other.touch()
            # Input numbers are zero-based line numbers in this one-map trace.
            sources = [f"f:1:{i}" for i in range(OFFSET, OFFSET + 4)]
            sources += [f"i:{i}" for i in (*range(7, 11), *range(15, 19))]
            expected = dict(events=23, observations=12, sources=sources)
            require(
                same(inspect(path, other, log), expected), (word, "source mismatch")
            )
    return dict(
        target=word,
        probes=[first, middle, last],
        events=rows,
        before_sha256=hashlib.sha256(before).hexdigest(),
        after_sha256=hashlib.sha256(after).hexdigest(),
    )


def run(root: Path, lean: bool) -> Report:
    receipt = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    original = (root / "old.so").read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    require(
        len(original) == 13088
        and digest == receipt["files_sha256"]["old"]
        and receipt["file_offsets"][0] == OFFSET,
        root,
    )
    trials = [trial(original, word, lean) for word in WORDS]

    # Erase only the write payloads and the four intermediate probe results.
    def visible(rows: list[str]) -> list[str]:
        return [
            row.rsplit(" ", 1)[0] if row.startswith("write ") or 11 <= i < 15 else row
            for i, row in enumerate(rows)
        ]

    common = visible(trials[0]["events"])
    require(all(visible(t["events"]) == common for t in trials), "different endpoints")
    return dict(initial_sha256=digest, trials=trials)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    args = parser.parse_args()
    require(
        sys.platform == "linux" and mmap.PAGESIZE == 4096,
        "requires Linux with 4 KiB pages",
    )
    runs = {}
    for cc in ("gcc", "clang"):
        for std in ("c17", "c++17"):
            name = f"{cc}/{std}"
            runs[name] = run(args.root / name, not args.native_only)
            print(name, [t["probes"] for t in runs[name]["trials"]])
    write_json(
        args.out,
        dict(
            checked_lean=not args.native_only,
            offset=OFFSET,
            mapping="ACCESS_COPY, 12288 bytes at offset zero, normalized base 0x401000 and fd 3",
            endpoint_check="entire file bytes, same open object, normalized trace excluding write payloads and middle read values",
            runs=runs,
        ),
    )


if __name__ == "__main__":
    main()
