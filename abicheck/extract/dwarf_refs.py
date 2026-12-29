# SPDX-License-Identifier: Apache-2.0
"""Follow a DWARF reference attribute to the DIE it names, in any unit."""

from __future__ import annotations

from typing import Any

from elftools.dwarf.compileunit import CompileUnit

from .dwarf_die_decoder import unit_end
from .dwarf_linked_forms import LINKED_FORM_PREFIX
from .parse_failures import note_debug_info_read_failure

__all__ = [
    "absolute_ref",
    "die_at",
    "full_member_declaration",
    "resolve_die_ref",
    "stub_definition",
]

_UNIT_FORMS = frozenset(f"DW_FORM_ref{size}" for size in ("1", "2", "4", "8", "_udata"))
_MEMBER_NAMES = ("DW_AT_linkage_name", "DW_AT_MIPS_linkage_name", "DW_AT_name")


def _owner(die: Any, CU: Any) -> Any:
    """The unit *die* was read from.

    A walk follows references across units (LTO partitions, type units, dwz
    partial units), so the unit it started in is not always the unit whose
    offsets *die*'s own references count from.
    """
    owner = getattr(die, "cu", None)
    return owner if isinstance(owner, CompileUnit) else CU


def absolute_ref(attr: Any, unit: Any) -> int | None:
    """The section offset *attr* names from *unit*; ``None`` for a signature."""
    form = attr.form
    if form == "DW_FORM_ref_sig8":
        return None
    value = int(attr.value)
    if form == "DW_FORM_ref_addr" or form.startswith(LINKED_FORM_PREFIX):
        return value
    return value + int(unit.cu_offset)


def die_at(unit: Any, offset: int) -> Any:
    """The DIE at section *offset*, in *unit* or in the unit that holds it.

    A stub for a type unit is replaced by the definition its signature names,
    so a type kept in ``.debug_types`` is never read as an incomplete one.
    """
    if not isinstance(unit, CompileUnit):
        return unit.get_DIE_from_refaddr(offset)
    if unit.cu_offset <= offset < unit_end(unit):
        return stub_definition(unit.get_DIE_from_refaddr(offset))
    return stub_definition(unit.dwarfinfo.get_DIE_from_refaddr(offset))


def stub_definition(die: Any) -> Any:
    """*die*, or the type-unit definition its signature names."""
    signature = die.attributes.get("DW_AT_signature")
    if signature is None or signature.form != "DW_FORM_ref_sig8":
        return die
    return die.dwarfinfo.get_DIE_by_sig8(signature.value)


def full_member_declaration(decl: Any) -> Any:
    """*decl*, or its counterpart in the type unit that defines its class.

    With type units a compile unit keeps only a stub of the class, whose
    member declarations drop everything a debugger finds in the type unit:
    the object parameter, virtuality, access, the vtable slot.
    """
    if getattr(getattr(decl, "dwarfinfo", None), "_abicheck_linked", None) is None:
        return decl
    owner = decl.get_parent()
    if owner is None or "DW_AT_signature" not in owner.attributes:
        return decl
    wanted = [decl.attributes.get(a) for a in _MEMBER_NAMES]
    for member in stub_definition(owner).iter_children():
        if member.tag == decl.tag and [
            member.attributes.get(a) and member.attributes[a].value
            for a in _MEMBER_NAMES
        ] == [w and w.value for w in wanted]:
            return member
    return decl


def resolve_die_ref(die: Any, attr_name: str, CU: Any) -> Any:
    """Resolve *die*'s reference attribute *attr_name* to the target DIE.

    Handles unit-relative references, ``DW_FORM_ref_addr`` (which may leave
    the unit), type signatures and supplementary-file references. Raises when
    the target cannot be found, and records a read failure when it had to be in
    *die*'s own unit.
    """
    unit = _owner(die, CU)
    attr = die.attributes[attr_name]
    offset = absolute_ref(attr, unit)
    if offset is None:
        return unit.dwarfinfo.get_DIE_by_sig8(attr.value)
    if attr.form not in _UNIT_FORMS or not isinstance(unit, CompileUnit):
        return die_at(unit, offset)
    # The target is in this very unit, so nothing but corruption loses it. A
    # reference that leaves the unit may name a companion file nobody gave.
    try:
        if not unit.cu_die_offset <= offset < unit_end(unit):
            raise ValueError(f"{attr_name} at {die.offset} leaves its unit")
        target = unit.get_DIE_from_refaddr(offset)
        if target.is_null():
            raise ValueError(f"{attr_name} at {die.offset} names no entry")
    except Exception as exc:
        note_debug_info_read_failure(f"broken reference: {exc!r}")
        raise
    return stub_definition(target)
