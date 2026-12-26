# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Whether a snapshot says what the members of a union are."""

from __future__ import annotations

from ..model.entities import RecordType

__all__ = ["union_members_known"]


def union_members_known(record: RecordType) -> bool:
    """Whether an empty member list of union *record* means it has none.

    A union with a size and no member is one the debug information did not
    describe in full: an empty union has size 0 in C and 1 byte in C++.
    """
    return bool(record.fields or record.is_opaque or (record.size_bits or 0) <= 8)
