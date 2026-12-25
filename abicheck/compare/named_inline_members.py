# SPDX-License-Identifier: Apache-2.0
"""Members whose unnamed record type only gained or lost a name.

``struct { int x; } m;`` and ``struct in { int x; } m;`` hold the same bytes.
The two sides are described by different means: a named record has offsets of
its own, an unnamed one only its members and what the producer stated of the
slot it stands in. They are the same type when the named record has the natural
layout of its members and the unnamed one states no other: a layout an
attribute asked for on either side is a difference, and so is a side that does
not say.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..diff_helpers import DECLARATOR_RE
from ..model.aggregate_spelling import (
    aggregate_spelling,
    is_anonymous_member,
    parse_aggregate,
)
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import (
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    RecordType,
    TypeField,
)
from ..model.lp64_scalars import lp64_scalar
from ..model.resolved_type import FIELD_SLOT, slot_key
from ..model.snapshot import AbiSnapshot
from .embedded_aggregates import same_shape
from .nameless_spelling import QUALIFIER, declarator_of, is_nameless
from .nameless_types import is_plain_record, last_name, tag_of
from .unnamed_layout import has_natural_layout, member_texts

__all__ = ["respelled_members", "without_named_inline_members"]

_RETYPED = (ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.UNION_FIELD_TYPE_CHANGED)


def without_named_inline_members(
    changes: list[Change],
    before: RecordType,
    after: RecordType,
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> list[Change]:
    """*changes* to one record minus the retypes that are only a new spelling.
    The records of each side are read only when a member was retyped."""
    if not any(c.kind in _RETYPED for c in changes):
        return changes
    same = _respelled_paths(before, after, old, new)
    return [c for c in changes if c.kind not in _RETYPED or c.field_name not in same]


def respelled_members(old: AbiSnapshot, new: AbiSnapshot) -> Callable[[str, str], bool]:
    """``(record, member)`` -> whether its unnamed type only got or lost a name."""
    answers: dict[str, frozenset[str]] = {}

    def respelled(record: str, member: str) -> bool:
        if record not in answers:
            pair = [
                [
                    t
                    for t in side.declarations.types
                    if (t.qualified_name or t.name) == record
                ]
                for side in (old, new)
            ]
            answers[record] = (
                _respelled_paths(pair[0][0], pair[1][0], old, new)
                if len(pair[0]) == len(pair[1]) == 1
                else frozenset()
            )
        return member in answers[record]

    return respelled


@dataclass(frozen=True)
class _Held:
    """The type of one member, on one side."""

    spelling: str
    #: Its members and the declarator after them, for a type without a name.
    shape: EmbeddedAggregate | None
    #: What the producer resolved the slot to.
    text: str | None

    @property
    def nameless(self) -> bool:
        return self.shape is not None or is_nameless(self.spelling)

    @property
    def declarator(self) -> str:
        read = parse_aggregate(self.spelling)
        return declarator_of(self.spelling) if read is None else read[1]

    def members(self) -> dict[str, _Held]:
        texts = member_texts(self.text)
        held = {}
        for member in self.shape.members if self.shape else ():
            read = parse_aggregate(member.type)
            held[member.name] = _Held(
                member.type, read[0] if read else None, texts.get(member.name)
            )
        return held


def _held(record: RecordType, member: TypeField, slots: Mapping[str, str]) -> _Held:
    shape = (record.embedded_aggregates or {}).get(member.name)
    key = slot_key(FIELD_SLOT, record.qualified_name or record.name, member.name)
    return _Held(member.type, shape, slots.get(key))


def _respelled_paths(
    before: RecordType, after: RecordType, old: AbiSnapshot, new: AbiSnapshot
) -> frozenset[str]:
    """The paths (``u.m``) of the members whose types differ only by a name."""
    found: set[str] = set()

    def same_but_for_the_name(was: _Held, now: _Held) -> bool:
        unnamed, named, side = (was, now, new) if was.nameless else (now, was, old)
        if unnamed.shape is None:
            return False
        tag = tag_of(QUALIFIER.sub("", DECLARATOR_RE.sub("", named.spelling)))
        records = [t for t in side.declarations.types if last_name(t.name) == tag]
        if len(records) != 1 or not has_natural_layout(unnamed.text, records[0]):
            return False
        shape = _shape_of(records[0])
        return shape is not None and same_shape(unnamed.shape, shape)

    def compare(path: str, was: _Held, now: _Held) -> None:
        if was.declarator != now.declarator:
            return
        if was.nameless != now.nameless:
            if same_but_for_the_name(was, now):
                found.add(path)
            return
        current = now.members()
        for name, member in was.members().items():
            if name in current:
                own = path if is_anonymous_member(name) else f"{path}.{name}"
                compare(own, member, current[name])

    slots = old.resolved_slot_types or {}, new.resolved_slot_types or {}
    old_fields = {f.name: f for f in before.fields}
    for field in after.fields:
        peer = old_fields.get(field.name)
        if peer is not None and (is_nameless(peer.type) or is_nameless(field.type)):
            compare(
                field.name,
                _held(before, peer, slots[0]),
                _held(after, field, slots[1]),
            )
    return frozenset(found)


def _shape_of(record: RecordType) -> EmbeddedAggregate | None:
    """*record* as an unnamed one, when nothing is lost by leaving out its name."""
    if (
        not is_plain_record(record)
        or record.anonymous_aggregates
        or not record.fields
        or not _natural_layout(record)
    ):
        return None
    members = []
    for member in record.fields:
        spelled = member.type
        inner = (record.embedded_aggregates or {}).get(member.name)
        if inner is not None:
            spelled = aggregate_spelling(inner) + declarator_of(spelled)
        elif is_nameless(spelled):
            return None
        members.append(
            EmbeddedAggregateMember(member.name, spelled, member.bitfield_bits)
        )
    kind = "union" if record.is_union else "struct"
    return EmbeddedAggregate(kind, tuple(members))


def _natural_layout(record: RecordType) -> bool:
    """Whether every member sits where its own size and alignment put it."""
    end = widest = 0
    for member in record.fields:
        extent = _extent(member)
        if extent is None or member.bitfield_bits is not None:
            return False
        size, align = extent
        start = 0 if record.is_union else -(-end // align) * align
        if member.offset_bits != start:
            return False
        end = max(end, start + size)
        widest = max(widest, align)
    return record.size_bits == -(-end // widest) * widest


def _extent(member: TypeField) -> tuple[int, int] | None:
    """The bits *member* takes and its alignment; ``None`` when not known."""
    fact = member.type_abi_fact
    if fact is not None and fact.is_present and fact.value is not None:
        return fact.value.size * 8, fact.value.align * 8
    bounds = re.findall(r"\[(\d+)\]", member.type)
    if not bounds or "*" in member.type:
        return None
    element = lp64_scalar(member.type.partition("[")[0])
    if element is None:
        return None
    size = element.size * 8
    for bound in bounds:
        size *= int(bound)
    return size, element.align * 8
