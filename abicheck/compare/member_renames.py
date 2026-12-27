# SPDX-License-Identifier: Apache-2.0
"""Pair a member that is gone with the one that took its slot.

Only a pair with one answer is a rename. In a union every member starts at the
same place, so members of one type are told apart by their count: as many gone
as new means each new one holds what a gone one held.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence

from ..diff_helpers import make_change
from ..diff_types_surface import RESERVED_FIELD
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.identity import EntityId

#: A member's name and all that must agree for a pair to hold the same bytes.
Slot = tuple[str, Hashable]


def member_renames(
    old: Sequence[Slot], new: Sequence[Slot], *, is_union: bool
) -> dict[str, str]:
    """``{gone name: new name}`` over members in declaration order."""
    old_names, new_names = {name for name, _ in old}, {name for name, _ in new}
    if not is_union:
        # Same position, and every member before it keeps its own type or is
        # reported for changing it.
        return {
            before: after
            for (before, was), (after, now) in zip(old, new, strict=False)
            if was == now and before not in new_names and after not in old_names
        }
    gone: dict[Hashable, list[str]] = {}
    fresh: dict[Hashable, list[str]] = {}
    for name, slot in old:
        if name not in new_names:
            gone.setdefault(slot, []).append(name)
    for name, slot in new:
        if name not in old_names:
            fresh.setdefault(slot, []).append(name)
    return {
        before: after
        for slot, names in gone.items()
        if len(names) == len(fresh.get(slot, ()))
        for before, after in zip(names, fresh[slot], strict=True)
    }


def rename_change(
    record: str,
    before: str,
    after: str,
    *,
    path: str = "",
    qualified_name: str | None = None,
    entity_id: EntityId | None = None,
) -> Change:
    """What a paired member reports; a reserved one that is put to use is fine."""
    used = RESERVED_FIELD.matches(before) and not RESERVED_FIELD.matches(after)
    return make_change(
        ChangeKind.USED_RESERVED_FIELD if used else ChangeKind.FIELD_RENAMED,
        symbol=record,
        name=record,
        old=path + before,
        new=path + after,
        qualified_name=qualified_name,
        entity_id=entity_id,
    )
