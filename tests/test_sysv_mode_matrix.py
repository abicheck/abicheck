# SPDX-License-Identifier: Apache-2.0
"""Check the counts on enumerated bytes and the exact Lean report partition."""

import csv
from collections import Counter
from itertools import product

from abicheck.compare.sysv_return import return_operands
from abicheck.extract.sysv_return_instructions import return_state
from abiforge.run.sysv_boundary_audit import RESEARCH
from abiforge.run.sysv_mode_matrix import FIXTURE, body_counts, matrix


def test_prefix_counts_against_exhaustive_short_bodies():
    instructions = [bytes.fromhex(code) for code in ("90", "fc", "fd", "0f77")]
    instructions += [
        bytes((15, op, m)) for op in (111, 127, 239) for m in range(192, 256)
    ]
    agenda = [b""]
    seen = Counter()
    while agenda:
        prefix = agenda.pop()
        mask = return_state(prefix + b"\xc3")
        assert mask is not None
        seen[mask] += 1
        if len(prefix) < 4:
            agenda.extend(
                prefix + op for op in instructions if len(prefix) + len(op) <= 4
            )
    assert sum(seen.values()) == 1500
    assert seen == body_counts(5, padding=False)
    # A two-byte body can end with RET or start with RET and have any tail.
    padded = Counter(return_state(b"\xc3" + bytes([byte])) for byte in range(256))
    padded.update(body_counts(2, padding=False))
    assert padded == body_counts(2, padding=True)


def test_mode_report_partition():
    with (RESEARCH / "sysv-mode-matrix.csv").open(encoding="utf-8", newline="") as f:
        assert matrix() == list(csv.DictReader(f))
    reports = {}
    with FIXTURE.open(encoding="utf-8", newline="") as f:
        for a, b, *fields in csv.reader(f, delimiter="\t"):
            pair = int(a), int(b)
            assert return_operands(*pair) == (tuple(fields[2:4]) if fields else None)
            reports[pair] = tuple(fields)
    states = (0, 16, 1024, 1040)
    assert set(reports) == set(product(states, repeat=2))
    assert sorted(Counter(reports.values()).values()) == [1, 1, 1, 2, 2, 9]
    for pad, key in ((False, "executed_pairs"), (True, "body_pairs")):
        assert (
            sum(int(row[key]) for row in matrix())
            == sum(body_counts(96, padding=pad).values()) ** 2
        )
