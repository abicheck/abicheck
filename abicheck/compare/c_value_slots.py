# SPDX-License-Identifier: Apache-2.0
"""Find builtin value types within C arrays and callable declarators."""

from __future__ import annotations

import re

from ..model import AbiSnapshot
from ..model.signature_token_scan import _find_matching_paren, _split_top_level_commas
from ..model.type_indirection import pointer_to_fixed_array
from .typedef_spelling_keys import TypedefSpellingIndex, typedef_target


def _array_suffix_start(spelling: str) -> int:
    """Strip numeric or incomplete array bounds from the right in one pass."""
    end = start = len(spelling)
    while end:
        while end and spelling[end - 1].isspace():
            end -= 1
        if not end or spelling[end - 1] != "]":
            break
        opening = spelling.rfind("[", 0, end - 1)
        if opening < 0:
            break
        bound = spelling[opening + 1 : end - 1].strip()
        if bound and not bound.isdecimal():
            break
        end = start = opening
    return start


def _callback_slots(spelling: str) -> list[str]:
    """Read callback slots in Clang declarators and CastXML's flattened spelling."""
    opening = re.search(r"\(\s*\*", spelling)
    if opening is None:
        return []
    declarator_end = _find_matching_paren(spelling, opening.start())
    args = spelling[declarator_end + 1 :].lstrip()
    if not args.startswith("("):
        return []
    args_end = _find_matching_paren(args, 0)
    if args_end == len(args):
        return []
    slots = [
        spelling[: opening.start()].strip(),
        *_split_top_level_commas(args[1:args_end]),
    ]
    declarator = spelling[opening.end() : declarator_end].strip()
    if declarator.startswith("("):
        slots.append(f"void {declarator}")
    tail = args[args_end + 1 :].strip()
    if tail.startswith("("):
        slots.append(f"void {tail}")
    return slots


def has_nested_c_value_type(
    spelling: str,
    snapshot: AbiSnapshot,
    aliases: TypedefSpellingIndex,
    base_names: frozenset[str],
    *,
    follow_data_pointers: bool = False,
    value_slot: bool = False,
    depth: int = 0,
) -> bool:
    """Find a builtin contract in an array, callback or inspected data pointer."""
    if depth == 16:
        return False
    seen: set[str] = set()
    while True:
        spelling = " ".join(
            word for word in spelling.split() if word not in {"const", "volatile"}
        )
        if follow_data_pointers and (array := pointer_to_fixed_array(spelling)):
            spelling = array[0].partition(" (")[0]
            value_slot = True
            continue
        if follow_data_pointers and spelling.endswith("*"):
            spelling = spelling.rstrip("* ")
            value_slot = True
            continue
        suffix_start = _array_suffix_start(spelling)
        if suffix_start < len(spelling):
            value_slot = True
            spelling = spelling[:suffix_start].strip()
        if spelling in base_names:
            return value_slot
        if slots := _callback_slots(spelling):
            return any(
                has_nested_c_value_type(
                    slot,
                    snapshot,
                    aliases,
                    base_names,
                    follow_data_pointers=follow_data_pointers,
                    value_slot=True,
                    depth=depth + 1,
                )
                for slot in slots
            )
        keys = aliases.keys_for(spelling)
        if len(keys) != 1 or keys[0] in seen:
            return False
        seen.add(keys[0])
        spelling = typedef_target(snapshot, keys[0])
