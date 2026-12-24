# SPDX-License-Identifier: Apache-2.0
"""Unnamed records a DWARF member or variable declares as its own type.

``struct { int x; int y; } s;`` reaches the snapshot as a member of type
``<anon>``. Its layout belongs to the member, so it is recorded there, in the
form the header producers use (``headers/castxml/unnamed_records.py``). So does
the one behind a pointer: nothing else in the snapshot names it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from ..dwarf_utils import attr_bool, attr_int, attr_str, resolve_die_ref
from ..model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from .nested_aggregate import nested_member_type

_MAX_DEPTH = 16
_MAX_HOPS = 64
_KINDS = {
    "DW_TAG_structure_type": "struct",
    "DW_TAG_class_type": "struct",
    "DW_TAG_union_type": "union",
}
#: What a declarator wraps around the record. A typedef is not among them: that
#: name is the type's own.
_TRANSPARENT = frozenset(
    {
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
        "DW_TAG_atomic_type",
        "DW_TAG_array_type",
        "DW_TAG_pointer_type",
        "DW_TAG_reference_type",
        "DW_TAG_rvalue_reference_type",
    }
)
_DECLARATOR = re.compile(r"\[\w*\]|[*&]")

#: ``(member DIE, CU) -> (type spelling, byte size)``.
Spell = Callable[[Any, Any], tuple[str, int]]


def owned(
    record: Any, children: Iterable[Any] | None, CU: Any, spell: Spell
) -> dict[str, EmbeddedAggregate] | None:
    """The members of *record* whose type is an unnamed record."""
    found = {}
    for child in record.iter_children() if children is None else children:
        if child.tag != "DW_TAG_member" or attr_bool(child, "DW_AT_external"):
            continue
        name = attr_str(child, "DW_AT_name")
        if name and (shape := owned_by(child, CU, spell)) is not None:
            found[name] = shape
    return found or None


def owned_by(
    declared: Any, CU: Any, spell: Spell, depth: int = 0
) -> EmbeddedAggregate | None:
    """The unnamed record the member or variable *declared* has as its type."""
    die = declared
    for _ in range(_MAX_HOPS):
        if "DW_AT_type" not in die.attributes:
            return None
        try:
            die = resolve_die_ref(die, "DW_AT_type", CU)
        except Exception:  # noqa: BLE001 - an unreadable type is unknown
            return None
        if die is None or die.tag not in _TRANSPARENT:
            break
    else:
        return None  # Damaged debug info: the wrappers form a cycle.
    if (
        die is None
        or die.tag not in _KINDS
        or depth >= _MAX_DEPTH
        or attr_str(die, "DW_AT_name")
        or attr_bool(die, "DW_AT_declaration")
    ):
        return None
    members = []
    for child in die.iter_children():
        if child.tag != "DW_TAG_member" or attr_bool(child, "DW_AT_artificial"):
            continue
        name = attr_str(child, "DW_AT_name")
        if not name:
            return None
        spelled = spell(child, CU)[0]
        inner = owned_by(child, CU, spell, depth + 1)
        if inner is not None:
            spelled = nested_member_type(inner, "".join(_DECLARATOR.findall(spelled)))
        if not spelled or "?" in spelled:
            return None
        bits = attr_int(child, "DW_AT_bit_size") or None
        members.append(EmbeddedAggregateMember(name, spelled, bits))
    return EmbeddedAggregate(_KINDS[die.tag], tuple(members)) if members else None
