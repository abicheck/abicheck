# SPDX-License-Identifier: Apache-2.0
"""The type an unnamed record is: its kind and its members in order."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .entities import EmbeddedAggregate, EmbeddedAggregateMember, RecordType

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


def member_type_spellings(record: RecordType) -> Iterator[str]:
    """Every type spelled in *record*: its members', and those of its members
    whose own type has no name and so no record that would list them."""
    yield from (member.type for member in record.fields)
    yield from unnamed_member_spellings(record)


def record_type_spellings(record: RecordType) -> list[str]:
    """:func:`member_type_spellings` and the bases: all *record* is built of."""
    bases = (*record.resolved_bases(), *record.resolved_virtual_bases())
    return [*member_type_spellings(record), *bases]


def unnamed_member_spellings(record: RecordType) -> Iterator[str]:
    """The types spelled inside the unnamed records *record* holds."""
    for shape in (record.embedded_aggregates or {}).values():
        yield from aggregate_type_spellings(shape)


def aggregate_type_spellings(aggregate: EmbeddedAggregate) -> Iterator[str]:
    """Every type spelled in *aggregate*, at any depth, without member names."""
    for member in aggregate.members:
        inner = parse_aggregate(member.type)
        if inner is None:
            yield member.type
        else:
            yield from aggregate_type_spellings(inner[0])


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
