# SPDX-License-Identifier: Apache-2.0
"""What a type written out by its members says beyond the members' declarations.

Two comparisons read an unnamed record. One goes member by member
(``compare/embedded_aggregates``) and knows an appended union variant or a
renamed member from a break; the other compares the whole type a slot resolves
to (``model/resolved_type``), with the offsets and sizes the producer stated,
and only knows equal from different. Either alone is wrong: the first cannot
see ``packed``, the second calls every edit another type. A pass that leaves a
finding to the other comparison asks here first whether that one has the
answer, so that a change of content is always told by one of them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import partial

from ..model.aggregate_spelling import aggregate_spelling
from ..model.change import Change
from ..model.change_catalog.assembled import REGISTRY
from ..model.change_catalog.registry import Verdict
from ..model.entities import EmbeddedAggregate, RecordType, TypeField
from ..model.resolved_type import UNNAMED_RECORD
from ..model.type_identifiers import IDENT_RE
from .nameless_spelling import declarator_of, is_nameless

__all__ = [
    "canonical_record_text",
    "has_natural_layout",
    "is_record",
    "keeps_member_layout",
    "member_content",
    "member_texts",
    "tells_a_break",
    "type_at",
]

#: A text cut at the records it writes out: literal parts and :class:`_Record`.
_Parts = tuple["str | _Record", ...]
#: What stands before a member's type: its bit offset and its width, if stated.
_PLACE = re.compile(r"^\d*:(?:\d+:)?")


class _Record:
    """``struct[8]{a:0:int;}`` with its members in order."""

    def __init__(self, head: str, members: list[tuple[str, _Parts]]) -> None:
        self.head, self.members = head, members

    def text(self) -> str:
        members = [f"{name}:{_text(held)};" for name, held in self.members]
        if self.head.partition("[")[0] == "union":
            members.sort()  # every member of a union starts at its beginning
        return f"{self.head}{{{''.join(members)}}}"


def _text(parts: _Parts) -> str:
    return "".join(p if isinstance(p, str) else p.text() for p in parts)


def _members(body: str) -> list[tuple[str, _Parts]]:
    found, depth, start = [], 0, 0
    for at, char in enumerate(body):
        depth += (char == "{") - (char == "}")
        if char == ";" and not depth:
            name, _, held = body[start:at].partition(":")
            found.append((name, _parse(held)))
            start = at + 1
    return found


def _parse(text: str) -> _Parts:
    parts: list[str | _Record] = []
    at = 0
    while (opened := UNNAMED_RECORD.search(text, at)) is not None:
        depth, end = 1, opened.end()
        while end < len(text) and depth:
            depth += (text[end] == "{") - (text[end] == "}")
            end += 1
        parts.append(text[at : opened.start()])
        body = text[opened.end() : end - 1]
        parts.append(_Record(opened[0][:-1], _members(body)))
        at = end
    parts.append(text[at:])
    return tuple(parts)


def canonical_record_text(text: str) -> str:
    """*text* with the members of each unnamed union in one order."""
    return _text(_parse(text)) if UNNAMED_RECORD.search(text) else text


def keeps_member_layout(before: str, after: str) -> bool:
    """Whether an old client finds every member it knows where it was.

    The kinds, sizes and alignments the texts state are equal, and every old
    member still has its place and type, if need be under a new name. What the
    new record has besides is an addition."""
    return _kept(_parse(before), _parse(after))


def _kept(before: _Parts, after: _Parts) -> bool:
    if len(before) != len(after) and 1 in (len(before), len(after)):
        # One side has a name: ``compare/named_inline_members`` judges the two.
        return True
    return len(before) == len(after) and all(
        _kept_record(old, new)
        if isinstance(old, _Record) and isinstance(new, _Record)
        else old == new
        for old, new in zip(before, after)
    )


def _kept_record(old: _Record, new: _Record) -> bool:
    if old.head != new.head:
        return False
    current = {name: held for name, held in new.members if name}
    known = {name for name, _ in old.members}
    free = [held for name, held in new.members if not name or name not in known]
    for name, held in old.members:
        if name in current:
            if not _kept(held, current[name]):
                return False
            continue
        match = next(filter(partial(_kept, held), free), None)
        if match is None:
            return False
        free.remove(match)
    return True


def is_record(text: str) -> bool:
    """Whether *text* writes out one record and nothing around it."""
    parts = [part for part in _parse(text) if part]
    return len(parts) == 1 and isinstance(parts[0], _Record)


def member_texts(text: str | None) -> dict[str, str]:
    """What *text* says of each member of the record it writes out."""
    record = _first_record(text)
    return {} if record is None else {name: _text(h) for name, h in record.members}


def type_at(text: str | None, path: str) -> str | None:
    """The type of the member at *path* (``u.m``) of the record *text* writes
    out, without its place. An anonymous member is not a step of the path."""
    record = _first_record(text)
    if record is None:
        return None
    name, _, rest = path.partition(".")
    for member, held in record.members:
        spelled = _text(held)
        if not member:
            found = type_at(spelled, path)
        elif member == name:
            found = type_at(spelled, rest) if rest else _PLACE.sub("", spelled)
        else:
            continue
        if found is not None:
            return found
    return None


def has_natural_layout(text: str | None, record: RecordType) -> bool:
    """Whether the unnamed record *text* writes out provably takes the size and
    the alignment *record* has, which has the same members without gaps."""
    unnamed = _first_record(text)
    if unnamed is None:
        return False  # its producer could not say
    # ``struct[size/align]``, ``struct[size]`` or ``struct[packed]``.
    stated = unnamed.head.partition("[")[2].partition("]")[0]
    if not stated:
        # An attribute of the record or of a member would have been named.
        return all(_text(held).startswith(":") for _, held in unnamed.members)
    size, _, align = stated.partition("/")
    if not align:  # DWARF counts bytes, and names an alignment as such
        return size.isdigit() and int(size) * 8 == record.size_bits
    return (size, align) == (str(record.size_bits), str(record.alignment_bits))


def _first_record(text: str | None) -> _Record | None:
    parts = _parse(text) if text else ()
    return next((part for part in parts if isinstance(part, _Record)), None)


def tells_a_break(changes: Iterable[Change]) -> bool:
    """Whether a member-by-member comparison already reports a break."""
    return any(
        (meta := REGISTRY.get(change.kind.value)) is not None
        and meta.default_verdict is Verdict.BREAKING
        for change in changes
    )


def member_content(record: RecordType, member: TypeField) -> str | None:
    """What the type of *member* is, or ``None`` when its reader had no name for
    it and kept nothing of what it declares."""
    shape = (record.embedded_aggregates or {}).get(member.name)
    if shape is not None:
        return _shape_content(shape, member.type)
    return None if _unread(member.type) else member.type


def _shape_content(shape: EmbeddedAggregate, spelling: str) -> str | None:
    if any(_unread(member.type) for member in shape.members):
        return None
    return aggregate_spelling(shape) + declarator_of(spelling)


def _unread(spelling: str) -> bool:
    # The enumerators of an unnamed enum are compared on their own.
    return "enum" not in IDENT_RE.findall(spelling) and is_nameless(spelling)
