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
from collections.abc import Iterable, Mapping

from ..diff_helpers import DECLARATOR_RE, make_change
from ..model.aggregate_spelling import parse_aggregate
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import (
    EnumType,
    RecordType,
)
from ..model.identity import EntityId
from ..model.snapshot import AbiSnapshot
from ..model.specialization_spelling import split_top_level
from ..model.undefined_records import undefined_records
from ..name_classification import canonicalize_type_name
from .embedded_aggregates import same_shape, shape_changes
from .nameless_spelling import (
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


def _bytag_of(declared: Iterable[RecordType | EnumType]) -> dict[str, object]:
    found: dict[str, object] = {}
    for one in declared:
        leaf = last_name(one.name)
        found[leaf] = None if leaf in found else one  # Ambiguous: no answer.
    return found


class AliasOwnedTags:
    """Which alias of the pair declares the same record or enum on both sides."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._old, self._new = old, new
        self._tables: tuple[dict[str, object], dict[str, object]] | None = None
        self._aliases: list[dict[str, set[str]]] | None = None

    def same_declaration(self, alias: str, was: str | None, now: str | None) -> bool:
        """Whether *alias*'s two targets differ only in how the tag is written."""
        if was is None or now is None:
            return False
        if sorted(QUALIFIER.findall(was)) != sorted(QUALIFIER.findall(now)):
            return False  # ``const S`` is another type than ``S``.
        old_tag = alias if is_nameless(was) else _tag_behind(was)
        new_tag = alias if is_nameless(now) else _tag_behind(now)
        if DECLARATOR_RE.search(was + now) and (
            is_nameless(was) or is_nameless(now) or not _another_tag(was, now)
        ):
            return False  # A pointer or an array is no tag's own name.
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

    def opaque_tag_renamed(self, was: str, now: str) -> bool:
        """Whether debug information only declares the tag either side names, and
        each side knows one of them: no record says that the types differ."""
        old_tag, new_tag = _tag_behind(was), _tag_behind(now)
        sides = (self._old, old_tag, new_tag), (self._new, new_tag, old_tag)
        return (
            not (is_nameless(was) or is_nameless(now))
            and _another_tag(was, now)
            and "<" not in was + now
            and all(
                own in _leaves(undefined_records(side))
                and other not in _leaves(undefined_records(side))
                and other not in table
                for (side, own, other), table in zip(
                    sides, self._declared(), strict=True
                )
            )
        )

    def same_handle(self, alias: str, was: str, now: str) -> bool:
        """Whether the token *alias* names is one type under a new tag."""
        return self.same_declaration(alias, was, now) or self.opaque_tag_renamed(
            was, now
        )

    def renamed_under_alias(self, gone: RecordType | EnumType) -> bool:
        """Whether *gone*, named only by its typedef, now has a tag of its own."""
        alias = gone.name.rsplit("::", 1)[-1]
        if self._aliases is None:
            self._aliases = [
                _targets_by_leaf(side.declarations.typedefs)
                for side in (self._old, self._new)
            ]
        was, now = (_only(table.get(alias)) for table in self._aliases)
        if was is None or not (is_nameless(was) or tag_of(was) == alias):
            return False
        return now is not None and self.same_declaration(alias, "", now)

    def _declared(self) -> tuple[dict[str, object], dict[str, object]]:
        if self._tables is None:
            old, new = (
                _bytag_of([*side.declarations.types, *side.declarations.enums])
                for side in (self._old, self._new)
            )
            self._tables = old, new
        return self._tables


def alias_changes(
    changes: Iterable[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* to the aliases, with each new target read as what it declares."""
    tags = AliasOwnedTags(old, new)
    found: list[Change] = []
    for change in changes:
        was, now = change.old_value or "", change.new_value or ""
        if change.kind is not ChangeKind.TYPEDEF_BASE_CHANGED:
            found.append(change)
        elif tags.same_declaration(change.symbol, change.old_value, change.new_value):
            continue
        elif tags.opaque_tag_renamed(was, now):
            found.append(
                make_change(
                    ChangeKind.TYPE_REMOVED,
                    symbol=_tag_behind(was),
                    description=f"Type removed: {_tag_behind(was)}; {change.symbol}"
                    f" now names {_tag_behind(now)}, and neither is defined in the debug"
                    " information",
                )
            )
        else:
            held = alias_target_changes(change.symbol, was, now, change.entity_id)
            found += [change] if held is None else held
    return found


def _leaves(names: Iterable[str]) -> set[str]:
    return {last_name(name) for name in names}


def _targets_by_leaf(typedefs: Mapping[str, str]) -> dict[str, set[str]]:
    table: dict[str, set[str]] = {}
    for name, target in typedefs.items():
        table.setdefault(name.rsplit("::", 1)[-1], set()).add(target)
    return table


def _only(found: set[str] | None) -> str | None:
    return next(iter(found)) if found and len(found) == 1 else None


def last_name(qualified: str) -> str:
    """The last component, with a specialization's argument list kept whole:
    ``B<n::X>`` for ``m::B<n::X>``, not ``X>``."""
    return split_top_level(qualified, "::")[-1]


def tag_of(spelling: str) -> str:
    return last_name(canonicalize_type_name(spelling))


def _tag_behind(spelling: str) -> str:
    """The tag *spelling* names, whatever qualifies or points to it."""
    return tag_of(QUALIFIER.sub("", DECLARATOR_RE.sub("", spelling)))


def _another_tag(was: str, now: str) -> bool:
    """Whether the tag is all that differs: ``A **`` and ``B **``."""
    old_tag, new_tag = _tag_behind(was), _tag_behind(now)
    return (
        old_tag != new_tag
        and old_tag.isidentifier()
        and new_tag.isidentifier()
        and _with_tag(was, old_tag, new_tag) == canonicalize_type_name(now)
    )


def _with_tag(spelling: str, tag: str, other: str) -> str:
    return re.sub(rf"\b{re.escape(tag)}\b", other, canonicalize_type_name(spelling))


def _same_enum(before: EnumType, after: EnumType) -> bool:
    return (
        before.is_scoped == after.is_scoped
        and before.underlying_type == after.underlying_type
        and bool(before.members)
        and before.members == after.members
    )


def is_plain_record(record: RecordType) -> bool:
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
        not is_plain_record(before)
        or not is_plain_record(after)
        or not before.size_bits
        or (before.is_union, before.size_bits) != (after.is_union, after.size_bits)
        or before.alignment_bits != after.alignment_bits
        or len(before.fields) != len(after.fields)
    ):
        return False
    old_shapes = before.embedded_aggregates or {}
    new_shapes = after.embedded_aggregates or {}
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
            or _with_tag(was.type, old_tag, new_tag) != canonicalize_type_name(now.type)
        ):
            return False
    return True
