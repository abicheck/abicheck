# SPDX-License-Identifier: Apache-2.0
"""Compare the vcall words reached by anchored virtual method thunks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.covariant_vbase import covariant_receiver_lookup
from ..model.decline_category import DeclineCategory
from ..model.secondary_destructors import exported_virtual_methods
from .declined_comparisons import record_declined
from .verified_vcall import mismatched_virtual_receiver

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.elf_facts import ElfMetadata
    from ..model.secondary_destructors import MethodVcalls

SECONDARY_METHOD_DECLINE = "Secondary virtual method "
COVARIANT_RECEIVER_DECLINE = "Covariant receiver "


def _retained_method_thunks(
    exports: set[str], *covariant_facts: MethodVcalls
) -> dict[str, int]:
    common = exported_virtual_methods(exports)
    # Local names are already anchored to an executable relocation by the reader.
    # Require the wrapped method to remain exported on both sides.
    for facts in covariant_facts:
        for slots in facts.values():
            for thunk, _, _ in slots.values():
                lookup = covariant_receiver_lookup(thunk)
                if lookup is not None and lookup[0] in exports:
                    common[thunk] = lookup[1]
    return common


def check_secondary_method_vcalls(
    old: ElfMetadata, new: ElfMetadata, tables: set[str]
) -> list[Change]:
    before = old.secondary_method_vcalls or {}
    after = new.secondary_method_vcalls or {}
    old_covariant = old.secondary_covariant_vcalls or {}
    new_covariant = new.secondary_covariant_vcalls or {}
    captured = (
        before.keys() | after.keys() | old_covariant.keys() | new_covariant.keys()
    )
    if not captured:
        return []
    changes: list[Change] = []
    exports = {s.name for s in old.symbols} & {s.name for s in new.symbols}
    common = _retained_method_thunks(exports, old_covariant, new_covariant)
    for table in sorted(tables & captured):
        old_slots = before.get(table, {}) | old_covariant.get(table, {})
        new_slots = after.get(table, {}) | new_covariant.get(table, {})
        for slot in sorted(old_slots.keys() | new_slots.keys(), key=int):
            left, right = old_slots.get(slot), new_slots.get(slot)
            if not any(row is not None and row[0] in common for row in (left, right)):
                continue
            if left is None or right is None or left[:2] != right[:2]:
                detail = "thunk or secondary address point could not be matched"
            else:
                target, address_point, old_word = left
                word_offset = address_point - common[target]
                new_word = right[2]
                if old_word is None or new_word is None:
                    detail = f"vcall word at byte offset {word_offset} was unavailable"
                elif old_word != new_word:
                    finding = mismatched_virtual_receiver(
                        old,
                        new,
                        table=table,
                        slot=slot,
                        thunk=target,
                        before=old_word,
                        after=new_word,
                    )
                    if finding is not None:
                        changes.append(finding)
                        continue
                    detail = (
                        f"vcall word at byte offset {word_offset} "
                        f"changed from {old_word:+d} to {new_word:+d}"
                    )
                else:
                    continue
            covariant = slot in old_covariant.get(
                table, {}
            ) or slot in new_covariant.get(table, {})
            prefix, category = (
                (COVARIANT_RECEIVER_DECLINE, DeclineCategory.COVARIANT_RECEIVER)
                if covariant
                else (SECONDARY_METHOD_DECLINE, DeclineCategory.SECONDARY_METHOD)
            )
            record_declined(
                table,
                f"{prefix}slot at byte offset {slot}: "
                f"{detail}; replay the affected call with a released client",
                category=category,
            )
    return changes
