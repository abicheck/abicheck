# SPDX-License-Identifier: Apache-2.0
"""Unnamed records a DWARF member or variable declares as its own type.

``struct { int x; int y; } s;`` reaches the snapshot as a member of type
``<anon>``. Its layout belongs to the member, so it is recorded there, in the
form the header producers use (``headers/castxml/unnamed_records.py``). So does
the one behind a pointer: nothing else in the snapshot names it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from typing import Any

from ..dwarf_utils import attr_bool, attr_int, attr_str, resolve_die_ref
from ..model import AccessLevel
from ..model.aggregate_spelling import anonymous_member_name
from ..model.entities import (
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    EnumMember,
    EnumType,
    RecordType,
)
from ..model.identity import ScopePath
from .dwarf_access import access_from_dwarf
from .dwarf_scope import record_scope_segment
from .dwarf_type_identities import default_member_access
from .headers.scope_segments import NO_ACCESS
from .headers.unnamed_enums import unnamed_enumerators
from .nested_aggregate import declarator, nested_member_type, unnamed_enum_type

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

#: ``(member DIE, CU) -> (type spelling, byte size)``.
Spell = Callable[[Any, Any], tuple[str, int]]


def owned(
    record: Any, children: Iterable[Any] | None, CU: Any, spell: Spell
) -> dict[str, EmbeddedAggregate] | None:
    """The members of *record* whose type is an unnamed record, those an
    anonymous member injects included."""
    found: dict[str, EmbeddedAggregate] = {}
    _collect(record.iter_children() if children is None else children, CU, spell, found)
    return found or None


def _collect(
    children: Iterable[Any],
    CU: Any,
    spell: Spell,
    found: dict[str, EmbeddedAggregate],
    depth: int = 0,
) -> None:
    for child in children:
        if child.tag != "DW_TAG_member" or attr_bool(child, "DW_AT_external"):
            continue
        name = attr_str(child, "DW_AT_name")
        if name:
            if (shape := owned_by(child, CU, spell)) is not None:
                found[name] = shape
        elif depth < _MAX_DEPTH and (inner := _unnamed_record(child, CU)) is not None:
            _collect(inner.iter_children(), CU, spell, found, depth + 1)


def _reached(declared: Any, CU: Any) -> Any | None:
    """The type *declared* has once its declarator is taken off."""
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
    return die


def _unnamed_record(declared: Any, CU: Any) -> Any | None:
    die = _reached(declared, CU)
    if (
        die is None
        or die.tag not in _KINDS
        or attr_str(die, "DW_AT_name")
        or attr_bool(die, "DW_AT_declaration")
    ):
        return None
    return die


def owned_by(
    declared: Any, CU: Any, spell: Spell, depth: int = 0
) -> EmbeddedAggregate | None:
    """The unnamed record the member or variable *declared* has as its type."""
    die = _unnamed_record(declared, CU) if depth < _MAX_DEPTH else None
    if die is None:
        return None
    members = []
    anonymous = 0
    for child in die.iter_children():
        if child.tag != "DW_TAG_member" or attr_bool(child, "DW_AT_artificial"):
            continue
        name = attr_str(child, "DW_AT_name")
        bits = attr_int(child, "DW_AT_bit_size") or None
        if not name:
            if bits is not None:
                continue  # Padding: GCC leaves it out altogether.
            anonymous += 1
            name = anonymous_member_name(anonymous)
        spelled = unnamed_enum_type(spell(child, CU)[0])
        inner = owned_by(child, CU, spell, depth + 1)
        if inner is not None:
            spelled = nested_member_type(inner, declarator(spelled))
        if not spelled or "?" in spelled:
            return None
        members.append(EmbeddedAggregateMember(name, spelled, bits))
    return EmbeddedAggregate(_KINDS[die.tag], tuple(members)) if members else None


def typedef_target(typedef: Any, CU: Any, spell: Spell) -> str:
    """The type *typedef* stands for; one it reaches through a declarator and
    that has no name is spelled by what it holds."""
    spelled = spell(typedef, CU)[0]
    around = declarator(spelled)
    if around and (shape := owned_by(typedef, CU, spell)) is not None:
        return nested_member_type(shape, around)
    return spelled


def owned_enumerators(
    die: Any,
    children: Iterable[Any] | None,
    CU: Any,
    scope: ScopePath,
    record: RecordType,
) -> list[EnumType]:
    """The constants of the unnamed enums that *record*'s members are of.

    A header names them in the scope around the enum, which is *record* also
    when unnamed records stand in between.
    """
    leaf = record.name.rsplit("::", 1)[-1]
    inside = (*scope, record_scope_segment(leaf, NO_ACCESS))
    found: dict[str, EnumType] = {}
    for enum in _member_enums(die, children, CU):
        for one in unnamed_enumerators(
            read_enumerators(enum), inside, (record.name,), None
        ):
            # Debug information keeps the qualified name in ``name`` itself.
            name = one.qualified_name or one.name
            found.setdefault(name, replace(one, name=name))
    return list(found.values())


def _member_enums(
    record: Any, children: Iterable[Any] | None, CU: Any, depth: int = 0
) -> Iterator[Any]:
    if depth >= _MAX_DEPTH:
        return
    for child in record.iter_children() if children is None else children:
        if child.tag != "DW_TAG_member" or attr_bool(child, "DW_AT_external"):
            continue
        die = _reached(child, CU)
        if die is None or attr_str(die, "DW_AT_name"):
            continue
        if die.tag in _KINDS:
            yield from _member_enums(die, None, CU, depth + 1)
        elif die.tag == "DW_TAG_enumeration_type" and _is_public(die, record, CU):
            yield die


def _is_public(enum: Any, record: Any, CU: Any) -> bool:
    default = default_member_access(record.tag, CU)
    stated = attr_int(enum, "DW_AT_accessibility")
    return access_from_dwarf(stated, default) is AccessLevel.PUBLIC


def read_enumerators(
    enum: Any, children: Iterable[Any] | None = None
) -> list[EnumMember]:
    """The named constants of the enumeration *enum*, in order."""
    return [
        EnumMember(name, attr_int(child, "DW_AT_const_value"))
        for child in (enum.iter_children() if children is None else children)
        if child.tag == "DW_TAG_enumerator" and (name := attr_str(child, "DW_AT_name"))
    ]
