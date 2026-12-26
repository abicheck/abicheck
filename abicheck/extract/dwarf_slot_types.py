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

from ..dwarf_utils import base_type_name, decode_member_location, resolve_type_die
from ..model import Function, Param, RecordType, Variable
from ..model.resolved_type import (
    ALIGNMENT_SLOT,
    FIELD_SLOT,
    RETURN_SLOT,
    TAG_SLOT,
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
from .dwarf_records import bitfield_offset_bits
from .dwarf_refs import resolve_die_ref
from .dwarf_variable_alignment import alignment_beyond_members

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
_TAGS = {**_RECORDS, "DW_TAG_enumeration_type": "enum"}
_TEMPLATE_PARAMETERS = frozenset(
    {"DW_TAG_template_type_param", "DW_TAG_template_value_param"}
)
#: On a type DIE each of these says more than the type it refers to.
_SPECIAL = ("DW_AT_alignment", "DW_AT_address_class", "DW_AT_GNU_vector")
#: What GCC puts the alignment of a record on once more.
_REPEATS = ("DW_TAG_array_type", "DW_TAG_typedef")
_NORMAL_CONVENTION = 1
#: ``=`` marks a record or enum without a name that no typedef stands before.
_MARK = re.compile("\x01(=?)(\\d+)\x01")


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
        #: Alias -> the tag of the type it is another name for.
        self._tags: dict[str, str | None] = {}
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
        repeated = special and _repeats_alignment(die, cu)
        text = None if special and not repeated else self._slot_text(die, cu)
        aligned = 0 if repeated else _number(die, "DW_AT_alignment")
        if aligned and self._alignments.setdefault(qualified, aligned) != aligned:
            self._alignments[qualified] = 0
        if self._typedefs.setdefault(qualified, text) != text:
            self._typedefs[qualified] = None
        target = resolve_type_die(die, cu)
        if target is not None and target.tag in _TAGS:
            name = _text(target, "DW_AT_name")
            if name in ("", qualified.rpartition("::")[2]):
                tag = f"{_TAGS[target.tag]} {name}".rstrip()
                if self._tags.setdefault(qualified, tag) != tag:
                    self._tags[qualified] = None

    def text(self, die: Any, cu: Any) -> str | None:
        """The type *die*'s ``DW_AT_type`` gives, for a row of :meth:`table`."""
        return self._slot_text(die, cu)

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
        if (
            any(name in die.attributes for name in _SPECIAL)
            and tag not in _RECORDS
            and not _repeats_alignment(die, cu)
        ):
            raise Unresolved
        if tag in ("DW_TAG_base_type", "DW_TAG_unspecified_type"):
            if not _text(die, "DW_AT_name"):
                raise Unresolved
            name = base_type_name(die)
            if name == "complex" or name.endswith("storage]"):
                raise Unresolved  # the width the name leaves out is not stated
            return arithmetic(name) or leaf(name)
        if tag in _RECORDS or tag == "DW_TAG_enumeration_type":
            self._look_inside(die, cu, depth)
            unnamed = "" if _text(die, "DW_AT_name") else "="
            return leaf(f"\x01{unnamed}{die.offset}\x01")
        if tag == "DW_TAG_typedef" and not self._states_alignment(cu):
            raise Unresolved
        if tag == "DW_TAG_typedef":
            return _named_by_typedef(self._target(die, cu, depth))
        if tag == "DW_TAG_restrict_type":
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
                where = _place(child, cu)
                text = render(self._target(child, cu, depth))
                members.append(f"{_text(child, 'DW_AT_name')}:{where}:{text};")
        except Unresolved:
            return
        if not members and size not in (0, 1):
            return  # GCC leaves the members of a transparent union out
        aligned = alignment_beyond_members(die)
        head = f"{size},aligned({aligned})" if aligned else str(size)
        self._shapes[die.offset] = f"{_RECORDS[die.tag]}[{head}]{{{''.join(members)}}}"

    # -- after the walk -----------------------------------------------------

    def _named(self, text: str, names: Mapping[int, str], depth: int = 0) -> str | None:
        missing = False

        def name(match: re.Match[str]) -> str:
            nonlocal missing
            offset = int(match[2])
            # A type unit joins a member's own record with an equal one that a
            # typedef names; the member still declares a record without a name.
            known = None if match[1] else names.get(offset)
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
        others: Iterable[tuple[str, str | None]] = (),
    ) -> dict[str, str]:
        """The table ``AbiSnapshot.resolved_slot_types`` stores."""
        rows: list[tuple[str, str | None]] = list(others)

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
        rows += [(slot_key(TAG_SLOT, k), v) for k, v in self._tags.items()]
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


def _named_by_typedef(rtype: RType) -> RType:
    """*rtype* where a typedef names it: an unnamed record answers to it."""
    if rtype[0] == "leaf" and str(rtype[2]).startswith("\x01="):
        return ("leaf", rtype[1], rtype[2].replace("=", "", 1))
    return rtype


def _repeats_alignment(die: Any, cu: Any) -> bool:
    """Whether the array or typedef *die* only repeats the alignment of the
    record it stands for. GCC writes it on both, and the record states it."""
    if die.tag not in _REPEATS or set(_SPECIAL[1:]) & set(die.attributes):
        return False
    element = die
    for _ in range(_MAX_DEPTH):
        try:
            element = resolve_die_ref(element, "DW_AT_type", cu)
        except Exception:  # noqa: BLE001 - an unreadable type is unknown
            return False
        if element.tag not in (*_REPEATS, *_QUALIFIERS):
            break
    aligned = _number(die, "DW_AT_alignment")
    return element.tag in _RECORDS and _number(element, "DW_AT_alignment") == aligned


def _place(member: Any, cu: Any) -> str:
    """Where *member* lies, however its DWARF version writes that: its bit
    offset, and the width of a bit-field."""
    attr = member.attributes.get("DW_AT_data_member_location")
    start = decode_member_location(None if attr is None else attr.value)
    width = _number(member, "DW_AT_bit_size")
    if width is None:
        bits = None if start is None else start * 8
    else:
        size = None
        if "DW_AT_byte_size" not in member.attributes:
            storage = resolve_type_die(member, cu)
            for _ in range(_MAX_DEPTH):
                if storage is None or "DW_AT_byte_size" in storage.attributes:
                    break
                storage = resolve_type_die(storage, cu)
            size = None if storage is None else _number(storage, "DW_AT_byte_size")
        bits = bitfield_offset_bits(member, cu, start, size, width)
    if bits is None:
        raise Unresolved
    return f"{bits}" if width is None else f"{bits}:{width}"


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
