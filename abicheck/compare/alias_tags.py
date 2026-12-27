# SPDX-License-Identifier: Apache-2.0
"""A type that lost the tag of its own name and kept the alias.

``typedef struct T {...} T;`` and ``typedef struct {...} T;`` are one type with
one layout, and every declaration spells it ``T`` on both sides. Source that
says ``struct T``, as a forward declaration has to, does not compile any more.
The other way round takes nothing from a client. A side that did not record the
tag proves nothing.
"""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.resolved_type import TAG_SLOT, is_tag_text, slot_key

__all__ = ["alias_tag_changes"]


def alias_tag_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.resolved_slot_types or {}, new.resolved_slot_types or {}
    prefix = slot_key(TAG_SLOT, "")
    changes = []
    for key in sorted(before.keys() & after.keys()):
        if not (
            key.startswith(prefix)
            and is_tag_text(before[key])
            and not is_tag_text(after[key])
        ):
            continue
        alias = key[len(prefix) :]
        name = alias.rpartition("::")[2]
        changes.append(
            make_change(
                ChangeKind.TYPE_REMOVED,
                symbol=name,
                description=f"Tag removed: {before[key]} no longer names a type;"
                f" only the typedef {name} does",
                old=before[key],
                new=name,
                qualified_name=alias,
                entity_id=old.declarations.typedef_entity_ids.get(alias),
            )
        )
    return changes
