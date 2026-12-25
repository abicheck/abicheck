# SPDX-License-Identifier: Apache-2.0
"""Tell a record or enum that got, lost or changed its *name* from another type.

A tag is how source spells a type, not what the type is. ``typedef struct {...}
T;`` and ``typedef struct T {...} T;`` declare one type, and so does an unnamed
member record that is given a tag. The declarations themselves say so: these
helpers compare what both sides hold, and answer "same" only when every fact
they need was read. Anything unknown leaves the caller's finding alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping

from ..model.aggregate_spelling import aggregate_spelling, parse_aggregate
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import (
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    EnumType,
    RecordType,
    TypeField,
)
from ..model.identity import EntityId
from ..model.lp64_scalars import lp64_scalar
from ..model.snapshot import AbiSnapshot
from ..model.specialization_spelling import split_top_level
from ..name_classification import canonicalize_type_name
from .embedded_aggregates import same_shape, shape_changes
from .nameless_spelling import (
    DECLARATOR,
    QUALIFIER,
    declarator_of,
    is_nameless,
    same_unread_type,
)


def alias_target_changes(
    alias: str, was: str, now: str, entity_id: EntityId | None = None
) -> list[Change] | None:
    """What a new target of *alias* comes to when an unnamed type is behind it.

    ``None`` when the targets say no more than their own text does.
    """
    if same_unread_type(was, now):
        return []
    old, new = parse_aggregate(was), parse_aggregate(now)
    if old is None or new is None or old[1] != new[1]:
        return None
    return shape_changes(alias, old[0], new[0], entity_id)


def _by_leaf(declared: Iterable[RecordType | EnumType]) -> dict[str, object]:
    found: dict[str, object] = {}
    for one in declared:
        leaf = _last_name(one.name)
        found[leaf] = None if leaf in found else one  # Ambiguous: no answer.
    return found


class AliasOwnedTags:
    """Which alias of the pair declares the same record or enum on both sides."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._old, self._new = old, new
        self._tables: tuple[dict[str, object], dict[str, object]] | None = None

    def same_declaration(self, alias: str, was: str | None, now: str | None) -> bool:
        """Whether *alias*'s two targets differ only in how the tag is written."""
        if was is None or now is None or DECLARATOR.search(was + now):
            return False
        old_tag = alias if is_nameless(was) else _leaf(was)
        new_tag = alias if is_nameless(now) else _leaf(now)
        old_table, new_table = self._declared()
        before, after = old_table.get(old_tag), new_table.get(new_tag)
        if before is None or after is None:
            return False
        if old_tag == new_tag:
            return type(before) is type(after)  # Their own diff decides.
        if old_tag in new_table or new_tag in old_table:
            return False  # Both types exist on one side: the alias moved.
        if "<" in old_tag or "<" in new_tag:
            return False  # Other arguments make another type, not another tag.
        if isinstance(before, EnumType) and isinstance(after, EnumType):
            return _same_enum(before, after)
        if isinstance(before, RecordType) and isinstance(after, RecordType):
            if before.is_opaque and after.is_opaque:
                # No consumer sees into either, when headers say so.
                return self._old.from_headers and self._new.from_headers
            return _same_record(before, after, old_tag, new_tag)
        return False

    def renamed_under_alias(self, gone: RecordType | EnumType) -> bool:
        """Whether *gone*, named only by its typedef, now has a tag of its own."""
        alias = gone.name.rsplit("::", 1)[-1]
        targets = [
            _alias_target(side.declarations.typedefs, alias)
            for side in (self._old, self._new)
        ]
        was, now = targets
        if was is None or not (is_nameless(was) or _leaf(was) == alias):
            return False
        return now is not None and self.same_declaration(alias, "", now)

    def _declared(self) -> tuple[dict[str, object], dict[str, object]]:
        if self._tables is None:
            old, new = (
                _by_leaf([*side.declarations.types, *side.declarations.enums])
                for side in (self._old, self._new)
            )
            self._tables = old, new
        return self._tables


def _alias_target(typedefs: Mapping[str, str], alias: str) -> str | None:
    found = {v for k, v in typedefs.items() if k.rsplit("::", 1)[-1] == alias}
    return found.pop() if len(found) == 1 else None


def _last_name(qualified: str) -> str:
    """The last component, with a specialization's argument list kept whole:
    ``B<n::X>`` for ``m::B<n::X>``, not ``X>``."""
    return split_top_level(qualified, "::")[-1]


def _leaf(spelling: str) -> str:
    return _last_name(canonicalize_type_name(spelling))


def _same_enum(before: EnumType, after: EnumType) -> bool:
    return (
        before.is_scoped == after.is_scoped
        and before.underlying_type == after.underlying_type
        and bool(before.members)
        and before.members == after.members
    )


def _plain(record: RecordType) -> bool:
    """A record whose fields say all there is about its layout."""
    return not (
        record.is_opaque
        or record.is_template_pattern
        or record.resolved_bases()
        or record.resolved_virtual_bases()
        or record.resolved_vtable()
    )


def _same_record(
    before: RecordType, after: RecordType, old_tag: str, new_tag: str
) -> bool:
    if (
        not _plain(before)
        or not _plain(after)
        or not before.size_bits
        or (before.is_union, before.size_bits) != (after.is_union, after.size_bits)
        or before.alignment_bits != after.alignment_bits
        or len(before.fields) != len(after.fields)
    ):
        return False
    old_shapes = before.embedded_aggregates or {}
    new_shapes = after.embedded_aggregates or {}
    own = re.compile(rf"\b{re.escape(old_tag)}\b")
    for was, now in zip(before.fields, after.fields, strict=True):
        if (
            was.name != now.name
            or was.offset_bits is None
            or was.offset_bits != now.offset_bits
            or was.bitfield_bits != now.bitfield_bits
        ):
            return False
        old_shape, new_shape = old_shapes.get(was.name), new_shapes.get(now.name)
        if old_shape is not None and new_shape is not None:
            if declarator_of(was.type) != declarator_of(now.type) or not same_shape(
                old_shape, new_shape
            ):
                return False
        elif (
            old_shape is not None
            or new_shape is not None
            or is_nameless(was.type)
            or own.sub(new_tag, canonicalize_type_name(was.type))
            != canonicalize_type_name(now.type)
        ):
            return False
    return True


def without_named_inline_members(
    changes: list[Change],
    before: RecordType,
    after: RecordType,
    old_types: Callable[[], Iterable[RecordType]],
    new_types: Callable[[], Iterable[RecordType]],
) -> list[Change]:
    """*changes* minus the type changes that are only a new spelling. The
    records of each side are read only when a member was retyped."""
    retyped = (ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.UNION_FIELD_TYPE_CHANGED)
    if not any(c.kind in retyped for c in changes):
        return changes
    same = _named_inline_members(before, after, old_types, new_types)
    return [c for c in changes if c.kind not in retyped or c.field_name not in same]


def respelled_members(old: AbiSnapshot, new: AbiSnapshot) -> Callable[[str, str], bool]:
    """``(record, member)`` -> whether its unnamed type only got or lost a name."""
    answers: dict[str, frozenset[str]] = {}

    def old_types() -> Iterable[RecordType]:
        return old.declarations.types

    def new_types() -> Iterable[RecordType]:
        return new.declarations.types

    def respelled(record: str, member: str) -> bool:
        if record not in answers:
            pair = [
                [t for t in side() if (t.qualified_name or t.name) == record]
                for side in (old_types, new_types)
            ]
            answers[record] = (
                _named_inline_members(pair[0][0], pair[1][0], old_types, new_types)
                if len(pair[0]) == len(pair[1]) == 1
                else frozenset()
            )
        return member in answers[record]

    return respelled


def _named_inline_members(
    before: RecordType,
    after: RecordType,
    old_types: Callable[[], Iterable[RecordType]],
    new_types: Callable[[], Iterable[RecordType]],
) -> frozenset[str]:
    """Members whose unnamed record type only gained or lost a name.

    ``struct { int x; } m;`` and ``struct in { int x; } m;`` hold the same
    bytes. The unnamed side records no offsets, so the named record must have
    the natural layout of its members: another one was asked for by attributes
    the unnamed record may not have had.
    """
    old_fields = {f.name: f for f in before.fields}
    same = set()
    for now in after.fields:
        was = old_fields.get(now.name)
        if was is None or is_nameless(was.type) == is_nameless(now.type):
            continue
        if is_nameless(was.type):
            shape = (before.embedded_aggregates or {}).get(now.name)
            named, types = now.type, new_types
        else:
            shape = (after.embedded_aggregates or {}).get(now.name)
            named, types = was.type, old_types
        if shape is None or declarator_of(was.type) != declarator_of(now.type):
            continue
        tag = _leaf(QUALIFIER.sub("", DECLARATOR.sub("", named)))
        found = [t for t in types() if _last_name(t.name) == tag]
        if len(found) == 1:
            other = _shape_of(found[0])
            if other is not None and same_shape(shape, other):
                same.add(now.name)
    return frozenset(same)


def _shape_of(record: RecordType) -> EmbeddedAggregate | None:
    """*record* as an unnamed one, when nothing is lost by leaving out its name."""
    if (
        not _plain(record)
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
