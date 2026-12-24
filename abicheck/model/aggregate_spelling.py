# SPDX-License-Identifier: Apache-2.0
"""The type an unnamed record is: its kind and its members in order."""

from __future__ import annotations

from .entities import EmbeddedAggregate


def aggregate_spelling(aggregate: EmbeddedAggregate) -> str:
    """``struct { int x; int y; }``."""
    members = [
        f"{member.type} {member.name}"
        + (f": {member.bitfield_bits}" if member.bitfield_bits is not None else "")
        for member in aggregate.members
    ]
    return f"{aggregate.kind} {{ {'; '.join(members)}; }}"
