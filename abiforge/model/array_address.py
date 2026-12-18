# SPDX-License-Identifier: Apache-2.0
"""Realize Lean's two address transitions in the Linux A2/A3 fixture."""

from __future__ import annotations

import csv
from pathlib import Path

from abiforge.model.compatibility_basis import Obligation
from abiforge.model.linux_coverage_map import LAYOUT_AXES

State = tuple[bool, bool, int]
Transition = tuple[State, State]
WITNESSES = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/array_address_basis.csv"
)
ADDRESS = Obligation(
    "linux-x86_64-sysv",
    "array-member-address",
    "rows[i].tag",
    "compiled layout assertions and frozen client reads",
)


def _state(offset: int, stride: int) -> State:
    if offset not in (0, 1) or stride not in LAYOUT_AXES["stride_bytes"]:
        raise ValueError("address witness outside the Row fixture")
    return False, bool(offset), stride


def address_witnesses(path: Path = WITNESSES) -> tuple[Transition, ...]:
    """No compiler, checker or reference run. Check the export before building."""
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        if next(rows, []) != ["old_offset", "old_stride", "new_offset", "new_stride"]:
            raise ValueError("invalid address witness header")
        pairs = tuple(
            (_state(int(a), int(s)), _state(int(b), int(t))) for a, s, b, t in rows
        )
    # ArrayAddress.detects_iff. A simultaneous change hides both omissions.
    effects = {(a[1] != b[1], a[2] != b[2]) for a, b in pairs}
    if len(pairs) != 2 or effects != {(True, False), (False, True)}:
        raise ValueError("expected one offset-only and one stride-only transition")
    return pairs
