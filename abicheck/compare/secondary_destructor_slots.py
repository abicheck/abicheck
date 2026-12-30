# SPDX-License-Identifier: Apache-2.0
"""Coverage gaps for anchored secondary complete/deleting destructor slots."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.decline_category import DeclineCategory
from ..model.elf_facts import SymbolType
from ..model.secondary_destructors import (
    SlotPair,
    ThunkPairs,
    exported_destructor_pairs,
    virtual_lookup_offset,
)
from .declined_comparisons import record_declined
from .verified_vcall import mismatched_virtual_receiver

if TYPE_CHECKING:
    from ..model.elf_facts import ElfMetadata

SECONDARY_DESTRUCTOR_DECLINE = "Secondary destructor "


def _anchored(row: SlotPair | None, common: ThunkPairs, adjustment: str) -> bool:
    if row is None or row[1] is None or row[2] is None:
        return False
    pair = (row[1], row[2])
    return pair in common and common[pair] in (None, adjustment)


def _prefix_change(
    old: ElfMetadata, new: ElfMetadata, table: str, kind: str, offset: int
) -> Change | None:
    left, right = (
        (meta.secondary_destructor_prefixes or {}).get(table, {}).get(str(offset))
        for meta in (old, new)
    )
    if left is None or right is None or left == right:
        return None
    previous_digit, _, previous_getter = left.partition(":")
    current_digit, _, current_getter = right.partition(":")
    getter = previous_getter or current_getter
    if (
        previous_getter and current_getter and previous_getter != current_getter
    ) or not getter:
        return None
    for meta in (old, new):
        aliases = meta.symbol_aliases.get(getter, [])
        if len(aliases) != 1 or aliases[0].sym_type is not SymbolType.FUNC:
            return None

    def describe(digit: str) -> str:
        return (
            "receiver adjustment only" if digit == "plain" else f"10 × state + {digit}"
        )

    before, after = describe(previous_digit), describe(current_digit)
    return Change(
        kind=ChangeKind.SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED,
        symbol=table,
        field_name=f"{kind} slot at byte offset {offset}",
        description=(
            f"Secondary destructor {kind} at byte offset {offset} in {table} "
            f"changed its entry effect on state read by {getter} from "
            f"{before!r} to {after!r}."
        ),
        old_value=before,
        new_value=after,
    )


def _compare_entry_effects(
    old: ElfMetadata, new: ElfMetadata, table: str, left: SlotPair, right: SlotPair
) -> list[Change]:
    changes: list[Change] = []
    for kind, offset, old_target, new_target in zip(
        ("D1", "D0"), (left[0], left[0] + 8), left[1:], right[1:], strict=True
    ):
        prefix = _prefix_change(old, new, table, kind, offset)
        if prefix is not None:
            changes.append(prefix)
        elif old_target != new_target:
            record_declined(
                table,
                f"{SECONDARY_DESTRUCTOR_DECLINE}{kind} slot at byte offset "
                f"{offset} points from {old_target or '(unresolved)'} to "
                f"{new_target or '(unresolved)'}; replay the affected "
                "destruction route with a released client",
                category=DeclineCategory.SECONDARY_DESTRUCTOR,
            )
    return changes


def check_secondary_destructor_slots(
    old: ElfMetadata, new: ElfMetadata, tables: set[str]
) -> list[Change]:
    before = old.secondary_destructor_slots or {}
    after = new.secondary_destructor_slots or {}
    if not before and not after:
        return []
    changes: list[Change] = []
    old_pairs = exported_destructor_pairs(s.name for s in old.symbols)
    new_pairs = exported_destructor_pairs(s.name for s in new.symbols)
    old_vcalls = old.secondary_destructor_vcalls or {}
    new_vcalls = new.secondary_destructor_vcalls or {}
    for table in sorted(tables & old_pairs.keys() & new_pairs.keys()):
        common = {
            pair: old_pairs[table][pair]
            for pair in old_pairs[table].keys() & new_pairs[table].keys()
        }
        old_groups, new_groups = before.get(table, {}), after.get(table, {})
        checked_words: set[int] = set()
        for adjustment in sorted(old_groups.keys() | new_groups.keys()):
            left = old_groups.get(adjustment)
            right = new_groups.get(adjustment)
            # A secondary header alone does not identify the first slots.
            # Require one side to name this class's ordered D1/D0 thunk pair.
            if not (
                _anchored(left, common, adjustment)
                or _anchored(right, common, adjustment)
            ):
                continue
            if left is None or right is None or left[0] != right[0]:
                record_declined(
                    table,
                    f"{SECONDARY_DESTRUCTOR_DECLINE}address point for adjustment "
                    f"-{adjustment} could not be matched on both sides",
                    category=DeclineCategory.SECONDARY_DESTRUCTOR,
                )
                continue
            changes.extend(_compare_entry_effects(old, new, table, left, right))

            if left != right or left[1] is None:
                continue
            word = virtual_lookup_offset(left[1], left[0])
            if word is None or word in checked_words:
                continue
            checked_words.add(word)
            old_word = old_vcalls.get(table, {}).get(str(word))
            new_word = new_vcalls.get(table, {}).get(str(word))
            if old_word is None or new_word is None:
                detail = "could not be read on both sides"
            elif old_word != new_word:
                finding = mismatched_virtual_receiver(
                    old,
                    new,
                    table=table,
                    slot=str(left[0]),
                    thunk=left[1],
                    before=old_word,
                    after=new_word,
                )
                if finding is not None:
                    changes.append(finding)
                    continue
                detail = f"changed from {old_word:+d} to {new_word:+d}"
            else:
                continue
            record_declined(
                table,
                f"{SECONDARY_DESTRUCTOR_DECLINE}vcall word at byte offset {word} "
                f"{detail}; replay the affected destruction route with a released client",
                category=DeclineCategory.SECONDARY_DESTRUCTOR,
            )
    return changes
