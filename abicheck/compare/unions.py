# SPDX-License-Identifier: Apache-2.0
"""Compare the alternatives of a union, named or unnamed.

Every alternative starts at the union's first byte, so an alternative is told
apart by its type and name only. Three things follow:

* one that provably keeps its type under a new name is a rename
  (``member_types``); where the type is not proved, it is one alternative
  removed and one added;
* their order moves no data, but the first one is what ``{value}`` without a
  designator initializes;
* removing one, or giving it another type, changes what existing code reads.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType
from .member_types import Member, MemberTypes, SameType, same_spelling

__all__ = [
    "first_alternative_changed",
    "first_alternative_finding",
    "renamed_alternatives",
    "union_member_changes",
]


def renamed_alternatives(
    old: Sequence[Member], new: Sequence[Member], same_type: SameType
) -> dict[str, str]:
    """Pair each removed alternative with an added one of the same type, in
    declaration order and one to one."""
    old_names, new_names = {m.name for m in old}, {m.name for m in new}
    added = [m for m in new if m.name not in old_names]
    pairs: dict[str, str] = {}
    for member in old:
        if member.name in new_names:
            continue
        match = next((m for m in added if same_type(member, m)), None)
        if match is not None:
            pairs[member.name] = match.name
            added.remove(match)
    return pairs


def first_alternative_changed(
    old: Sequence[Member], new: Sequence[Member], same_type: SameType
) -> tuple[Member, Member] | None:
    """The two first alternatives, when the old first one still exists behind
    one of another type. A removed or retyped one is its own finding."""
    if not old or not new:
        return None
    before, after = old[0], new[0]
    kept = {m.name: m for m in new}
    name = renamed_alternatives(old, new, same_type).get(before.name, before.name)
    if (
        name not in kept
        or name == after.name
        or not same_spelling(before, kept[name])
        or same_spelling(before, after)
    ):
        return None
    return before, after


def first_alternative_finding(
    name: str,
    path: str,
    old: Sequence[Member],
    new: Sequence[Member],
    before: RecordType,
    after: RecordType,
    same_type: SameType,
) -> list[Change]:
    """The finding for the union *path* names within record *name*."""
    pair = first_alternative_changed(old, new, same_type)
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
    before: RecordType,
    after: RecordType,
    types: MemberTypes,
    *,
    cv_facts_reliable: bool,
) -> list[Change]:
    """The member findings of one matched pair of unions."""
    same_type = types.within(before, after)
    # Bare, not the qualified matching key — see diff_types._diff_types.
    name = before.name
    entity_id = before.entity_id or after.entity_id
    old_fields = {f.name: f for f in before.fields}
    new_fields = {f.name: f for f in after.fields}
    renames = renamed_alternatives(before.fields, after.fields, same_type)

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
            name, name, before.fields, after.fields, before, after, same_type
        )
    )
    return changes
