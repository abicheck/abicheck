# SPDX-License-Identifier: Apache-2.0
"""Trailing flexible array member comparisons for C and GNU aggregates."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model import RecordType, TypeField
from ..model.c_array_declarators import (
    flexible_array_element_spelling,
    is_flexible_array_member,
)
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..name_classification import canonicalize_type_name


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

    return changes
