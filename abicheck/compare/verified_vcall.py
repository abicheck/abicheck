# SPDX-License-Identifier: Apache-2.0
"""Compare a verified virtual receiver with its complete object's address."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import ElfMetadata


def mismatched_virtual_receiver(
    old: ElfMetadata,
    new: ElfMetadata,
    *,
    table: str,
    slot: str,
    thunk: str,
    before: int | None,
    after: int | None,
) -> Change | None:
    old_top = (old.secondary_verified_vcall_tops or {}).get(table, {}).get(slot)
    new_top = (new.secondary_verified_vcall_tops or {}).get(table, {}).get(slot)
    if (
        old_top is None
        or old_top >= 0
        or new_top != old_top
        or before != old_top
        or after is None
        or after == new_top
    ):
        return None
    return Change(
        kind=ChangeKind.VTABLE_THUNK_OFFSET_CHANGED,
        symbol=thunk,
        field_name=f"{table} slot at byte offset {slot}",
        old_value=str(before),
        new_value=str(after),
        description=(
            f"Virtual receiver at byte offset {slot} in {table} uses "
            f"{after:+d} instead of the verified complete-object adjustment "
            f"{old_top:+d} for {thunk}."
        ),
    )
