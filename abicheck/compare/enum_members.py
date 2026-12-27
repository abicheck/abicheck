# SPDX-License-Identifier: Apache-2.0
"""What became of the enumerators one side declares and the other does not."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import EnumType
from ..model.snapshot import AbiSnapshot
from .hidden_definition import hidden_definition_compared, not_compared


def removed_enumerator(old: EnumType, new: EnumType, member: str, value: int) -> Change:
    return make_change(
        ChangeKind.ENUM_MEMBER_REMOVED,
        symbol=f"{old.name}::{member}",
        name=old.name,
        detail=member,
        old_value=str(value),
        entity_id=old.entity_id or new.entity_id,
    )


def enum_became_opaque(
    old: EnumType, new: EnumType, sides: tuple[AbiSnapshot, AbiSnapshot]
) -> list[Change] | None:
    """The findings of a side that lists no enumerators; ``None`` if both do.

    The header still declares the enum but lists none of its enumerators.

    That is ``enum class E : int;``: the definition moved out of the header.
    It says nothing about the values the library handles, so no enumerator is
    reported as removed, and a second finding says when nothing compared them.
    Debug information holds the library's definition, so there an empty list is
    a real one, unless every unit only declares the enum. Then no value of that
    side is known, and the finding says that the old ones were not compared.
    """
    if old.enumerators_unseen or new.enumerators_unseen:
        unlisted = new.enumerators_unseen and bool(old.members)
        return [not_compared(old.name, old, new, debug_only=True)] if unlisted else []
    if not old.members or new.members or not sides[1].from_headers:
        return None
    changes = [
        make_change(
            ChangeKind.TYPE_BECAME_OPAQUE,
            symbol=old.name,
            name=old.name,
            old_value="complete",
            new_value="opaque",
            entity_id=old.entity_id or new.entity_id,
        )
    ]
    if not hidden_definition_compared(*sides, new):
        changes.append(not_compared(old.name, old, new))
    return changes


def enum_renames(old: Mapping[str, int], new: Mapping[str, int]) -> dict[str, str]:
    """Match removed and added enumerators by value when both names are unique."""

    def unmatched(
        side: Mapping[str, int], other: Mapping[str, int]
    ) -> dict[int, list[str]]:
        groups: dict[int, list[str]] = defaultdict(list)
        for name, value in side.items():
            if name not in other:
                groups[value].append(name)
        return groups

    removed = unmatched(old, new)
    added = unmatched(new, old)
    return {
        names[0]: added[value][0]
        for value, names in removed.items()
        if len(names) == 1 and len(added.get(value, ())) == 1
    }
