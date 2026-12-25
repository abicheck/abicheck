# SPDX-License-Identifier: Apache-2.0
"""Compare the alternatives of a union, named or unnamed.

Every alternative starts at the union's first byte, so an alternative is told
apart by its type and name only. Three things follow:

* one that keeps its type under a new name is a rename;
* their order moves no data, but the first one is what ``{value}`` without a
  designator initializes;
* removing one, or giving it another type, changes what existing code reads.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model import canonicalize_type_name
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType

__all__ = [
    "first_alternative_changed",
    "first_alternative_finding",
    "renamed_alternatives",
    "union_member_changes",
]


class Alternative(Protocol):
    """The part of a union member both record models state."""

    @property
    def name(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def bitfield_bits(self) -> int | None: ...


def _representation(member: Alternative) -> tuple[str, int | None]:
    return canonicalize_type_name(member.type), member.bitfield_bits


def renamed_alternatives(
    old: Sequence[Alternative], new: Sequence[Alternative]
) -> dict[str, str]:
    """Pair each removed alternative with an added one of the same type, in
    declaration order and one to one."""
    old_names, new_names = {m.name for m in old}, {m.name for m in new}
    added = [m for m in new if m.name not in old_names]
    pairs: dict[str, str] = {}
    for member in old:
        if member.name in new_names:
            continue
        match = next(
            (m for m in added if _representation(m) == _representation(member)), None
        )
        if match is not None:
            pairs[member.name] = match.name
            added.remove(match)
    return pairs


def first_alternative_changed(
    old: Sequence[Alternative], new: Sequence[Alternative]
) -> tuple[Alternative, Alternative] | None:
    """The two first alternatives, when the old first one still exists behind
    one of another type. A removed or retyped one is its own finding."""
    if not old or not new:
        return None
    before, after = old[0], new[0]
    kept = {m.name: m for m in new}
    name = renamed_alternatives(old, new).get(before.name, before.name)
    if (
        name not in kept
        or name == after.name
        or _representation(kept[name]) != _representation(before)
        or _representation(before) == _representation(after)
    ):
        return None
    return before, after


def first_alternative_finding(
    name: str,
    path: str,
    old: Sequence[Alternative],
    new: Sequence[Alternative],
    before: RecordType,
    after: RecordType,
) -> list[Change]:
    """The finding for the union *path* names within record *name*."""
    pair = first_alternative_changed(old, new)
    if pair is None:
        return []
    return [
        make_change(
            ChangeKind.UNION_FIRST_MEMBER_CHANGED,
            symbol=name,
            name=path,
            old=pair[0].name,
            new=pair[1].name,
            qualified_name=after.qualified_name or before.qualified_name,
            entity_id=before.entity_id or after.entity_id,
        )
    ]


def union_member_changes(
    before: RecordType, after: RecordType, *, cv_facts_reliable: bool
) -> list[Change]:
    """The member findings of one matched pair of unions."""
    # Bare, not the qualified matching key — see diff_types._diff_types.
    name = before.name
    entity_id = before.entity_id or after.entity_id
    old_fields = {f.name: f for f in before.fields}
    new_fields = {f.name: f for f in after.fields}
    renames = renamed_alternatives(before.fields, after.fields)

    def emit(kind: ChangeKind, member: str, old: str | None, new: str | None) -> Change:
        return make_change(
            kind,
            symbol=name,
            name=name,
            detail=member,
            field_name=member,
            old_value=old,
            new_value=new,
            entity_id=entity_id,
        )

    changes: list[Change] = []
    for member, earlier in old_fields.items():
        later = new_fields.get(member)
        if member in renames:
            changes.append(
                make_change(
                    ChangeKind.FIELD_RENAMED,
                    symbol=name,
                    name=name,
                    old=member,
                    new=renames[member],
                    entity_id=entity_id,
                )
            )
        elif later is None:
            changes.append(
                emit(ChangeKind.UNION_FIELD_REMOVED, member, earlier.type, None)
            )
        elif _field_type_genuinely_changed(
            earlier.type, later.type, cv_facts_reliable=cv_facts_reliable
        ):
            changes.append(
                emit(
                    ChangeKind.UNION_FIELD_TYPE_CHANGED,
                    member,
                    earlier.type,
                    later.type,
                )
            )
    changes.extend(
        emit(ChangeKind.UNION_FIELD_ADDED, member, None, later.type)
        for member, later in new_fields.items()
        if member not in old_fields and member not in renames.values()
    )
    changes.extend(
        first_alternative_finding(
            name, name, before.fields, after.fields, before, after
        )
    )
    return changes
