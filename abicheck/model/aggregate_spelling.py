# SPDX-License-Identifier: Apache-2.0
"""The type an unnamed record is: its kind and its members in order."""

from __future__ import annotations

import re

from .entities import EmbeddedAggregate, EmbeddedAggregateMember

#: The type of a member whose enum has no name. Its enumerators are recorded on
#: their own (``model/unnamed_enums.py``), so an edit of one is not a new type.
UNNAMED_ENUM = "enum <enum>"
_ANONYMOUS = "<anonymous#"
_OPEN = re.compile(r"(struct|union) \{ ")
_MEMBER = re.compile(r"(.+) (\S+)")
_BIT_FIELD = re.compile(r"(.+) (\S+): (\d+)")


def anonymous_member_name(position: int) -> str:
    """The key of the *position*-th member that has neither a name nor a tag."""
    return f"{_ANONYMOUS}{position}>"


def is_anonymous_member(name: str) -> bool:
    return name.startswith(_ANONYMOUS)


def aggregate_spelling(aggregate: EmbeddedAggregate) -> str:
    """``struct { int x; int y; }``."""
    members = [
        f"{member.type} {member.name}"
        + (f": {member.bitfield_bits}" if member.bitfield_bits is not None else "")
        for member in aggregate.members
    ]
    return f"{aggregate.kind} {{ {'; '.join(members)}; }}"


def parse_aggregate(spelling: str) -> tuple[EmbeddedAggregate, str] | None:
    """Undo :func:`aggregate_spelling`: the record and the declarator after it."""
    opened = _OPEN.match(spelling)
    if opened is None:
        return None
    depth, start, rows = 1, opened.end(), []
    for at in range(start, len(spelling)):
        char = spelling[at]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if not depth:
                break
        elif char == ";" and depth == 1:
            rows.append(spelling[start:at])
            start = at + 2
    else:
        return None
    members = []
    for row in rows:
        read = _BIT_FIELD.fullmatch(row) or _MEMBER.fullmatch(row)
        if read is None:
            return None
        bits = int(read[3]) if read.re is _BIT_FIELD else None
        members.append(EmbeddedAggregateMember(read[2], read[1], bits))
    if not members:
        return None
    return EmbeddedAggregate(opened[1], tuple(members)), spelling[at + 1 :]
