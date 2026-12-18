# SPDX-License-Identifier: Apache-2.0
"""Map the Row fixture's address facts to abicheck's typed, bit-valued rows."""

from __future__ import annotations

from abiforge.model.array_address import State
from abiforge.model.exact import Bytes, ExactRow, FindingAssertion, FindingScope


def address_assertion(old: State, new: State) -> FindingAssertion:
    offset = "TYPE_FIELD_OFFSET_CHANGED"
    size = "TYPE_SIZE_CHANGED"
    scope = FindingScope(frozenset({offset, size}), frozenset({"Row"}))
    rows = []
    if old[1] != new[1]:
        for name, pos in (("tag", int(old[1])), ("sibling", int(not old[1]))):
            rows.append(ExactRow(offset, "Row", name, Bytes(pos), Bytes(1 - pos)))
    if old[2] != new[2]:
        rows.append(ExactRow(size, "Row", old=Bytes(old[2]), new=Bytes(new[2])))
    return FindingAssertion(scope, tuple(rows))
