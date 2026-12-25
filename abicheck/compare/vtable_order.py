# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Whether two vtable lists differ only in the order the source declares them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from ..model import Function, RecordType, resolved_fact_value
from ..model.name_decoration.itanium_structors import names_destructor
from .base_class_diff import primary_bases

__all__ = ["only_declaration_order_differs"]


def _inherits_destructor_slot(name: str, types: Mapping[str, RecordType]) -> bool:
    """Whether a primary base of *name* lists a virtual destructor."""
    return any(
        names_destructor(entry)
        for base in primary_bases(name, types)
        for entry in resolved_fact_value(types[base].vtable_fact, [])
    )


def _inherited_entries(
    name: str, vtable: list[str], types: Mapping[str, RecordType]
) -> list[str]:
    """The entries of *vtable* that a direct base of *name* lists too, in order."""
    record = types.get(name)
    bases = resolved_fact_value(record.cxx_direct_bases_fact, ()) if record else ()
    listed = {
        entry
        for base in bases or ()
        if (known := types.get(base.identity)) is not None
        for entry in resolved_fact_value(known.vtable_fact, [])
    }
    return [entry for entry in vtable if entry in listed]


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

    A slot is stated for the class that declares the virtual. It does not place
    one that *name* inherits, so inherited entries must keep their order: two
    bases that trade places move each other's virtuals in *name*.
    """
    if Counter(old_vtable) != Counter(new_vtable):
        return False
    if _inherited_entries(name, old_vtable, old_types) != _inherited_entries(
        name, new_vtable, new_types
    ):
        return False
    for entry in set(old_vtable):
        before, after = old_funcs.get(entry), new_funcs.get(entry)
        old_slot = before.vtable_index if before is not None else None
        new_slot = after.vtable_index if after is not None else None
        if old_slot is not None and new_slot is not None:
            if old_slot != new_slot:
                return False
        elif not (
            names_destructor(entry)
            and _inherits_destructor_slot(name, old_types)
            and _inherits_destructor_slot(name, new_types)
        ):
            return False
    return True
