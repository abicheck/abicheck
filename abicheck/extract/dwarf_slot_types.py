# SPDX-License-Identifier: Apache-2.0
"""The resolved type of each declaration slot in one DWARF walk.

A typedef DIE says what it names, so following every reference gives the type
itself. A record or enum becomes a mark holding its DIE offset, because the walk
often reads a slot before the type it names; :meth:`SlotTypes.table` puts the
qualified names in once every unit is read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ..model import Function, Param, RecordType, Variable
from ..model.resolved_type import (
    ALIGNMENT_SLOT,
    FIELD_SLOT,
    RETURN_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    RType,
    Unresolved,
    arithmetic,
    array,
    function,
    leaf,
    member_pointer,
    parameter,
    parameter_slot,
    pointer,
    qualify,
    render,
    slot_key,
)
from .dwarf_refs import resolve_die_ref

__all__ = ["SlotTypes"]

_MAX_DEPTH = 48
_POINTERS = {
    "DW_TAG_pointer_type": "*",
    "DW_TAG_reference_type": "&",
    "DW_TAG_rvalue_reference_type": "&&",
}
_QUALIFIERS = {"DW_TAG_const_type": "const", "DW_TAG_volatile_type": "volatile"}
_RECORDS = {
    "DW_TAG_structure_type": "struct",
    "DW_TAG_class_type": "class",
    "DW_TAG_union_type": "union",
}
_TEMPLATE_PARAMETERS = frozenset(
    {"DW_TAG_template_type_param", "DW_TAG_template_value_param"}
)
#: On a type DIE each of these says more than the type it refers to.
_SPECIAL = ("DW_AT_alignment", "DW_AT_address_class", "DW_AT_GNU_vector")
_NORMAL_CONVENTION = 1
_MARK = re.compile("\x01(\\d+)\x01")


def _text(die: Any, name: str) -> str:
    attr = die.attributes.get(name)
    value = b"" if attr is None else attr.value
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


def _number(die: Any, name: str) -> int | None:
    attr = die.attributes.get(name)
    return attr.value if attr is not None and isinstance(attr.value, int) else None


class SlotTypes:
    def __init__(self) -> None:
        self._memo: dict[int, RType | None] = {}
        self._slots: dict[tuple[int, str], str] = {}
        self._typedefs: dict[str, str | None] = {}
        #: Alias -> the bytes its attribute aligns to, 0 when units disagree.
        self._alignments: dict[str, int] = {}
        #: Offset of an unnamed record -> its members, spelled with marks.
        self._shapes: dict[int, str] = {}
        #: A record named without the template arguments it has.
        self._ambiguous: set[int] = set()
        #: Unit offset -> whether it states a typedef's alignment.
        self._aligned_units: dict[int, bool] = {}
        self._owners: list[Any] = []  # keeps every id() in use alive

    def note(self, owner: Any, fact: str, die: Any, cu: Any) -> None:
        """Record the type *die*'s ``DW_AT_type`` gives *owner*."""
        text = self._slot_text(die, cu, isinstance(owner, Param))
        if text is not None:
            self._slots[(id(owner), fact)] = text
            self._owners.append(owner)

    def typedef(self, qualified: str, die: Any, cu: Any) -> None:
        special = any(name in die.attributes for name in _SPECIAL)
        text = None if special else self._slot_text(die, cu)
        aligned = _number(die, "DW_AT_alignment")
        if aligned and self._alignments.setdefault(qualified, aligned) != aligned:
            self._alignments[qualified] = 0
        if self._typedefs.setdefault(qualified, text) != text:
            self._typedefs[qualified] = None

    def _slot_text(self, die: Any, cu: Any, adjust: bool = False) -> str | None:
        try:
            rtype = self._target(die, cu, 0)
            return render(parameter(rtype) if adjust else rtype)
        except (Unresolved, RecursionError):
            return None

    def _target(self, die: Any, cu: Any, depth: int) -> RType:
        if "DW_AT_type" not in die.attributes:
            return leaf("void")
        if depth > _MAX_DEPTH:
            raise Unresolved
        try:
            target = resolve_die_ref(die, "DW_AT_type", cu)
        except Exception as exc:  # noqa: BLE001 - an unreadable type is unknown
            raise Unresolved from exc
        if target.offset in self._memo:
            known = self._memo[target.offset]
            if known is None:
                raise Unresolved
            return known
        self._memo[target.offset] = None  # a cycle meets this and stops
        known = self._memo[target.offset] = self._type(target, cu, depth + 1)
        return known

    def _type(self, die: Any, cu: Any, depth: int) -> RType:
        tag = die.tag
        if any(name in die.attributes for name in _SPECIAL) and tag not in _RECORDS:
            raise Unresolved
        if tag in ("DW_TAG_base_type", "DW_TAG_unspecified_type"):
            name = _text(die, "DW_AT_name")
            return arithmetic(name) or leaf(name)
        if tag in _RECORDS or tag == "DW_TAG_enumeration_type":
            self._look_inside(die, cu, depth)
            return leaf(f"\x01{die.offset}\x01")
        if tag == "DW_TAG_typedef" and not self._states_alignment(cu):
            raise Unresolved
        if tag in ("DW_TAG_typedef", "DW_TAG_restrict_type"):
            return self._target(die, cu, depth)
        if tag in _QUALIFIERS:
            return qualify(self._target(die, cu, depth), _QUALIFIERS[tag])
        if tag in _POINTERS:
            return pointer(self._target(die, cu, depth), _POINTERS[tag])
        if tag == "DW_TAG_array_type":
            rtype = self._target(die, cu, depth)
            for bound in reversed(_bounds(die)):
                rtype = array(rtype, bound)
            return rtype
        if tag == "DW_TAG_ptr_to_member_type":
            try:
                owner = resolve_die_ref(die, "DW_AT_containing_type", cu)
            except Exception as exc:  # noqa: BLE001 - an unreadable type is unknown
                raise Unresolved from exc
            self._look_inside(owner, cu, depth)
            return member_pointer(
                f"\x01{owner.offset}\x01", self._target(die, cu, depth)
            )
        if tag == "DW_TAG_subroutine_type":
            return self._function(die, cu, depth)
        raise Unresolved

    def _states_alignment(self, cu: Any) -> bool:
        """Whether this unit's compiler writes an aligned typedef's alignment.

        GCC does from release 8 unless held to strict DWARF 4; Clang does in
        DWARF 5 only. Any other compiler's silence proves nothing."""
        key = getattr(cu, "cu_offset", -1)
        if key not in self._aligned_units:
            producer = "" if cu is None else _text(cu.get_top_DIE(), "DW_AT_producer")
            version = 0 if cu is None else cu.header.get("version", 0)
            gnu = re.search(r"\bGNU \S+ (\d+)", producer)
            if gnu is not None:
                known = int(gnu[1]) >= 8
                known = known and (version >= 5 or "-gstrict-dwarf" not in producer)
            else:
                known = version >= 5 and ("clang" in producer or "LLVM" in producer)
            self._aligned_units[key] = known
        return self._aligned_units[key]

    def _function(self, die: Any, cu: Any, depth: int) -> RType:
        convention = _number(die, "DW_AT_calling_convention")
        if convention not in (None, _NORMAL_CONVENTION):
            raise Unresolved
        parameters: list[RType] = []
        variadic = False
        for child in die.iter_children():
            if child.tag == "DW_TAG_formal_parameter":
                parameters.append(self._target(child, cu, depth))
            elif child.tag == "DW_TAG_unspecified_parameters":
                variadic = True
        return function(self._target(die, cu, depth), parameters, variadic)

    def _look_inside(self, die: Any, cu: Any, depth: int) -> None:
        """Note what a bare name would hide about a record."""
        name = _text(die, "DW_AT_name")
        if name:
            if "<" not in name and any(
                child.tag in _TEMPLATE_PARAMETERS for child in die.iter_children()
            ):
                self._ambiguous.add(die.offset)
            return
        if die.offset in self._shapes:
            return
        if "DW_AT_declaration" in die.attributes:
            return
        size = _number(die, "DW_AT_byte_size")
        if die.tag not in _RECORDS:
            # An enum by its size: another enumerator leaves the type alone.
            if size is not None:
                self._shapes[die.offset] = f"enum[{size}]"
            return
        members = []
        try:
            for child in die.iter_children():
                if child.tag == "DW_TAG_inheritance":
                    return
                if child.tag != "DW_TAG_member":
                    continue
                place = _number(child, "DW_AT_data_member_location")
                bit = _number(child, "DW_AT_data_bit_offset")
                width = _number(child, "DW_AT_bit_size")
                where = ",".join(
                    "" if n is None else str(n) for n in (place, bit, width)
                )
                text = render(self._target(child, cu, depth))
                members.append(f"{_text(child, 'DW_AT_name')}:{where}:{text};")
        except Unresolved:
            return
        self._shapes[die.offset] = f"{_RECORDS[die.tag]}[{size}]{{{''.join(members)}}}"

    # -- after the walk -----------------------------------------------------

    def _named(self, text: str, names: Mapping[int, str], depth: int = 0) -> str | None:
        missing = False

        def name(match: re.Match[str]) -> str:
            nonlocal missing
            offset = int(match[1])
            known = names.get(offset)
            if known is None and depth < _MAX_DEPTH and offset in self._shapes:
                known = self._named(self._shapes[offset], names, depth + 1)
            if known is None or offset in self._ambiguous:
                missing = True
                return ""
            return known

        found = _MARK.sub(name, text)
        return None if missing else found

    def table(
        self,
        names: Mapping[int, str],
        functions: Iterable[Function],
        variables: Iterable[Variable],
        records: Iterable[RecordType],
    ) -> dict[str, str]:
        """The table ``AbiSnapshot.resolved_slot_types`` stores."""
        rows: list[tuple[str, str | None]] = []

        def add(key: str, owner: Any, fact: str = "type_identities_fact") -> None:
            rows.append((key, self._slots.get((id(owner), fact))))

        for entry in functions:
            add(
                slot_key(RETURN_SLOT, entry.mangled),
                entry,
                "return_type_identities_fact",
            )
            for i, param in enumerate(entry.params):
                add(slot_key(parameter_slot(i), entry.mangled), param)
        for variable in variables:
            add(slot_key(VARIABLE_SLOT, variable.mangled), variable)
        for record in records:
            for field in record.fields:
                owner = record.qualified_name or record.name
                add(slot_key(FIELD_SLOT, owner, field.name), field)
        rows += [(slot_key(TYPEDEF_SLOT, k), v) for k, v in self._typedefs.items()]
        table: dict[str, str] = {}
        dropped: set[str] = set()
        for key, text in rows:
            known = None if text is None else self._named(text, names)
            if known is None or table.setdefault(key, known) != known:
                dropped.add(key)
        for alias, aligned in self._alignments.items():
            if aligned and alias in self._typedefs and self._typedefs[alias] is None:
                table[slot_key(ALIGNMENT_SLOT, alias)] = str(aligned * 8)
        return {key: text for key, text in table.items() if key not in dropped}


def _bounds(die: Any) -> list[str]:
    """The array's bounds, outermost first; ``""`` for one DWARF leaves open."""
    bounds = []
    for child in die.iter_children():
        if child.tag != "DW_TAG_subrange_type":
            continue
        count = _number(child, "DW_AT_count")
        upper = _number(child, "DW_AT_upper_bound")
        for name in ("DW_AT_count", "DW_AT_upper_bound"):
            if name in child.attributes and _number(child, name) is None:
                raise Unresolved  # a run-time bound
        if count is None and upper is not None:
            count = upper + 1
        bounds.append("" if count is None or count < 0 else str(count))
    return bounds
