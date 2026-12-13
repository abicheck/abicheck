# SPDX-License-Identifier: Apache-2.0
"""Trailing flexible array member comparisons for C and GNU aggregates."""

from __future__ import annotations

from abicheck.diff_helpers import make_change
from abicheck.model.c_array_declarators import (
    flexible_array_element_spelling,
    is_flexible_array_member,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import RecordType, TypeField
from abicheck.name_classification import canonicalize_type_name


def flexible_element_type(field: TypeField) -> str | None:
    spelling = flexible_array_element_spelling(field.type)
    return None if spelling is None else canonicalize_type_name(spelling)


def diff_flexible_array_member(
    name: str,
    t_old: RecordType,
    t_new: RecordType,
) -> list[Change]:
    """Describe trailing array changes, including those with equal struct size."""
    changes: list[Change] = []
    old_fam = (
        t_old.fields[-1]
        if t_old.fields and is_flexible_array_member(t_old.fields[-1].type)
        else None
    )
    new_fam = (
        t_new.fields[-1]
        if t_new.fields and is_flexible_array_member(t_new.fields[-1].type)
        else None
    )

    if old_fam is None and new_fam is None:
        return changes

    if old_fam is not None and new_fam is None:
        changes.append(
            make_change(
                ChangeKind.FLEXIBLE_ARRAY_MEMBER_CHANGED,
                symbol=name,
                description=f"Flexible array member removed: {name}::{old_fam.name}",
                old_value=old_fam.type,
                new_value="(removed)",
                entity_id=t_old.entity_id or t_new.entity_id,
            )
        )
    elif old_fam is None and new_fam is not None:
        # FAM added
        changes.append(
            make_change(
                ChangeKind.FLEXIBLE_ARRAY_MEMBER_CHANGED,
                symbol=name,
                description=f"Flexible array member added: {name}::{new_fam.name}",
                old_value="(none)",
                new_value=new_fam.type,
                entity_id=t_old.entity_id or t_new.entity_id,
            )
        )
    elif old_fam is not None and new_fam is not None:
        # Both have FAM — check if element type changed
        if flexible_element_type(old_fam) != flexible_element_type(new_fam):
            changes.append(
                make_change(
                    ChangeKind.FLEXIBLE_ARRAY_MEMBER_CHANGED,
                    symbol=name,
                    description=(
                        f"Flexible array member element type changed: "
                        f"{name}::{old_fam.name} ({old_fam.type} → {new_fam.type})"
                    ),
                    old_value=old_fam.type,
                    new_value=new_fam.type,
                    entity_id=t_old.entity_id or t_new.entity_id,
                )
            )

            # The general field matcher skips the two trailing flexible
            # members when their names differ. An element retype still changes
            # the ABI of clients indexing that tail at the retained offset.
            if (
                old_fam.name != new_fam.name
                and old_fam.offset_bits is not None
                and old_fam.offset_bits == new_fam.offset_bits
            ):
                changes.append(
                    make_change(
                        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                        symbol=name,
                        name=name,
                        detail=f"{old_fam.name} → {new_fam.name}",
                        old=old_fam.type,
                        new=new_fam.type,
                        qualified_name=t_new.qualified_name or t_old.qualified_name,
                        field_name=old_fam.name,
                        entity_id=t_old.entity_id or t_new.entity_id,
                    )
                )

    return changes
