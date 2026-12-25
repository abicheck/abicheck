# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Whether two vtable lists differ only in the order the source declares them."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping

from ..model import Function, RecordType, resolved_fact_value
from .base_class_diff import primary_bases

__all__ = ["only_declaration_order_differs"]

#: A destructor in a vtable list: GCC's ``...D4Ev``, clang's ``~Name``.
_DESTRUCTOR_ENTRY = re.compile(r"D[0-9]Ev$|^~")


def _inherits_destructor_slot(name: str, types: Mapping[str, RecordType]) -> bool:
    """Whether a primary base of *name* lists a virtual destructor."""
    return any(
        _DESTRUCTOR_ENTRY.search(entry)
        for base in primary_bases(name, types)
        for entry in resolved_fact_value(types[base].vtable_fact, [])
    )


def only_declaration_order_differs(
    name: str,
    old_vtable: list[str],
    new_vtable: list[str],
    old_funcs: Mapping[str, Function],
    new_funcs: Mapping[str, Function],
    old_types: Mapping[str, RecordType],
    new_types: Mapping[str, RecordType],
) -> bool:
    """Whether the same virtuals are declared in another order at the same slots.

    DWARF states each virtual's slot, which outranks the source order the list
    was read in. Compilers leave out a destructor's, so that one is placed only
    when both sides inherit it from a primary base; a destructor the class
    introduces can move while every stated slot stays.
    """
    if Counter(old_vtable) != Counter(new_vtable):
        return False
    for entry in set(old_vtable):
        before, after = old_funcs.get(entry), new_funcs.get(entry)
        old_slot = before.vtable_index if before is not None else None
        new_slot = after.vtable_index if after is not None else None
        if old_slot is not None and new_slot is not None:
            if old_slot != new_slot:
                return False
        elif not (
            _DESTRUCTOR_ENTRY.search(entry)
            and _inherits_destructor_slot(name, old_types)
            and _inherits_destructor_slot(name, new_types)
        ):
            return False
    return True
