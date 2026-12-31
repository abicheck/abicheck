# SPDX-License-Identifier: Apache-2.0
"""Count P3 × P6 programs by byte budget, retaining exact report multiplicities."""

from __future__ import annotations

import csv
import sys
from collections import Counter
from itertools import product
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_mode_bytes.tsv"


def body_counts(limit: int, *, padding: bool) -> Counter[int]:
    """Count instruction streams ending in RET, plus optional arbitrary suffixes.

    Prefixes end on instruction boundaries. The first RET at a boundary
    uniquely determines the split even when an MMX ModRM byte equals C3.
    """
    if not 1 <= limit <= 96:
        raise ValueError("a bounded body includes its RET")
    prefixes: list[Counter[int]] = [Counter() for _ in range(limit)]
    prefixes[0][0] = 1
    counts: Counter[int] = Counter()
    for n, states in enumerate(prefixes):
        suffixes = (256 ** (limit - n) - 1) // 255 if padding else 1
        for state, count in states.items():
            counts[state] += count * suffixes
            if n + 1 < limit:
                prefixes[n + 1][state] += count
                prefixes[n + 1][state | 16] += count
                prefixes[n + 1][state & ~16] += count
            if n + 2 < limit:
                prefixes[n + 2][state & ~1024] += count
            if n + 3 < limit:
                prefixes[n + 3][state | 1024] += count * 3 * 64
    return counts


def matrix() -> list[dict[str, str]]:
    """Aggregate the 16 Lean transitions by full diagnostic, including silence."""
    counts = body_counts(96, padding=True)
    executed = body_counts(96, padding=False)
    groups: dict[tuple[str, ...], list[tuple[int, int]]] = {}
    seen = set()
    with FIXTURE.open(encoding="utf-8", newline="") as stream:
        for row in csv.reader(stream, delimiter="\t"):
            old, new, *report = row
            pair = int(old), int(new)
            if not report:
                report = [""] * 5
            elif len(report) != 5 or not all(report):
                raise ValueError(f"incomplete mode report at {pair}")
            if pair in seen:
                raise ValueError(f"invalid mode report at {pair}")
            groups.setdefault(tuple(report), []).append(pair)
            seen.add(pair)
    if seen != set(product(counts, repeat=2)) or len(groups) != 6:
        raise ValueError("incomplete return report matrix")
    return [
        {
            "old_mask": str(keys[0][0]),
            "new_mask": str(keys[0][1]),
            "state_pairs": str(len(keys)),
            "executed_pairs": str(sum(executed[a] * executed[b] for a, b in keys)),
            "body_pairs": str(sum(counts[a] * counts[b] for a, b in keys)),
            **dict(zip(("kind", "symbol", "old", "new", "text"), report, strict=True)),
        }
        for report, keys in groups.items()
    ]


if __name__ == "__main__":
    rows = matrix()
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
