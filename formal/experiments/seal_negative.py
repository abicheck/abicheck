# SPDX-License-Identifier: Apache-2.0
"""Test SealInspect directly against saved evidence and altered projections.

python -B -m formal.experiments.seal_negative /tmp/seals/c17

Only the Lean reader runs. All edits are in memory or in a private copy.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .live_tables import require
from .seal_compare import inspect, tape
from .seal_native import SCENARIOS, replay


def controls(root: Path) -> int:
    root = root.resolve()
    case = SCENARIOS["rescueBoth"]
    directory = root / case.name / "trace"
    row = replay(directory)
    ops, calls = tape(directory)
    normal = inspect(root, case, row, ops)
    parts = ops.split(",")
    seals = [i for i, p in enumerate(parts) if ":" in p]
    first, right, _, _, client = seals[:5]
    require(normal["calls"] == calls and len(seals) in (5, 6), "unexpected baseline")

    # Splitting a single write leaves every protection at the same offset.
    n = int(parts[first - 1])
    require(n > 1, "short write")
    split = parts[: first - 1] + ["1", str(n - 1)] + parts[first:]
    require(inspect(root, case, row, ",".join(split)) == normal, "split write")

    wrong = row["events"].copy()
    wrong[wrong.index("bind peer extra")] = "bind peer owner"
    inspect(root, case, {**row, "events": wrong}, ops, reject=True)
    inspect(root, case, {**row, "exit": row["exit"] ^ 1}, ops, reject=True)

    swapped = parts.copy()
    swapped[first], swapped[right] = swapped[right], swapped[first]
    # If the loader has no separate final call, use a disjoint page below
    # the executable as a stand-in for that optional successful protection.
    disjoint = f"{0x100000}:4096"
    extra = parts[seals[5]] if len(seals) == 6 else disjoint
    last = seals[-1]
    prefix, suffix = parts[: client + 1], parts[last + 1 :]
    bad = {
        "swapped protections": swapped,
        "mid-line seal": parts[: first - 1]
        + [str(n - 1), parts[first], "1"]
        + parts[first + 1 :],
        "missing byte": parts[:-1] + [str(int(parts[-1]) - 1)],
        "zero count": ["0", *parts],
        "reserved page": prefix + [f"{0x400000}:4096"] + suffix,
        "duplicate extra": prefix + [extra, extra] + suffix,
    }
    for label, altered in bad.items():
        try:
            inspect(root, case, row, ",".join(altered), reject=True)
        except ValueError as exc:
            raise ValueError(label) from exc

    miss = SCENARIOS["partialPeer"]
    folder = root / miss.name / "trace"
    refusal = replay(folder)
    short, _ = tape(folder)
    inspect(root, miss, refusal, short)
    inspect(root, miss, refusal, short + "," + disjoint, reject=True)

    # Move only the right reader's seal to the preceding complete line,
    # before the peer binding. Keep every original write count in order.
    raw = (directory / "loader.log").read_bytes()
    word = raw.index(b"`peer' [TAG_1.0]", raw.index(b"checking for version"))
    line = raw.rindex(b"\n", 0, word) + 1
    at = calls[1][0]
    j = right
    while at > line:
        j -= 1
        at -= int(parts[j])
    require(at == line and first < j < right, "binding must start at a write boundary")
    moved = parts.copy()
    moved.insert(j, moved.pop(right))
    inspect(root, case, row, ",".join(moved), reject=True)

    # Keep operations and normalized events fixed while changing one raw
    # lookup of equal length. Never overwrite the archived loader output.
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / "archive"
        shutil.copytree(root, copy)
        require(inspect(copy, case, row, ops) == normal, "relocated archive")
        log = copy / case.name / "trace" / "loader.log"
        log.write_bytes(raw[:word] + b"`slot" + raw[word + 5 :])
        inspect(copy, case, row, ops, reject=True)
    return len(bad) + 5


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(
        f"{args.root}: accepted split write and rejected {controls(args.root)} altered receipts"
    )
