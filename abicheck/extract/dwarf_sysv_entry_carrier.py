# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Read the machine register of a small aggregate passed to a C-linked export at a SysV AMD64 entry."""

from __future__ import annotations

from typing import Any

from elftools.dwarf.locationlists import (  # type: ignore[import-untyped]
    BaseAddressEntry,
    LocationEntry,
    LocationExpr,
    LocationParser,
)

from ..dwarf_utils import attr_bool, attr_int, attr_str, resolve_die_ref
from ..model.dwarf_calling_conventions import named_convention as _named_convention
from ..model.dwarf_facts import AdvancedDwarfMetadata
from .dwarf_export_bindings import C_LANGUAGES, default_export_names
from .dwarf_type_alignment import _decode_member_location, _unwrap_qualifiers

_C_LINKAGE_LANGUAGES = C_LANGUAGES | {0x04, 0x19, 0x1A, 0x21, 0x2A, 0x2B}
_AGGREGATES = frozenset({"DW_TAG_structure_type", "DW_TAG_union_type"})
_REGISTERS = {0x55: "rdi", 0x61: "xmm0"}


def _floating_payload(parameter: Any, unit: Any) -> int:
    if "DW_AT_type" not in parameter.attributes:
        return 0
    aggregate = _unwrap_qualifiers(resolve_die_ref(parameter, "DW_AT_type", unit), unit)
    if aggregate is None:
        return 0
    size = attr_int(aggregate, "DW_AT_byte_size")
    if aggregate.tag not in _AGGREGATES or not 4 <= size <= 8:
        return 0
    members = [
        member
        for member in aggregate.iter_children()
        if member.tag == "DW_TAG_member" and attr_str(member, "DW_AT_name")
    ]
    if len(members) != 1:
        return 0
    member = members[0]
    if (
        "DW_AT_bit_size" in member.attributes
        or attr_int(member, "DW_AT_data_bit_offset") != 0
        or "DW_AT_type" not in member.attributes
        or (
            "DW_AT_data_member_location" in member.attributes
            and _decode_member_location(member) != 0
        )
        or (
            aggregate.tag == "DW_TAG_structure_type"
            and "DW_AT_data_member_location" not in member.attributes
        )
    ):
        return 0
    scalar = _unwrap_qualifiers(resolve_die_ref(member, "DW_AT_type", unit), unit)
    if scalar is None:
        return 0
    payload_size = attr_int(scalar, "DW_AT_byte_size")
    if (
        scalar.tag != "DW_TAG_base_type"
        or attr_int(scalar, "DW_AT_encoding") != 4  # DW_ATE_float
        or payload_size not in (4, 8)
        or payload_size > size
    ):
        return 0
    return payload_size


def _register(expression: list[int], payload_size: int) -> str | None:
    if not expression:
        return None
    if len(expression) != 1 and expression[1:] != [0x93, payload_size]:  # DW_OP_piece
        return None
    return _REGISTERS.get(expression[0])


def _entry_register(
    unit: Any, parameter: Any, address: int, size: int, parser: Any
) -> str | None:
    location = parameter.attributes.get("DW_AT_location")
    if location is None or "DW_AT_start_scope" in parameter.attributes:
        return None
    if not parser.attribute_has_location(location, unit["version"]):
        return None
    parsed = parser.parse_from_attribute(location, unit["version"], die=parameter)
    if isinstance(parsed, LocationExpr):
        return _register(parsed.loc_expr, size)
    base = attr_int(unit.get_top_DIE(), "DW_AT_low_pc")
    entries: list[str | None] = []
    for row in parsed:
        if isinstance(row, BaseAddressEntry):
            base = row.base_address
        elif isinstance(row, LocationEntry):
            # Default locations have no explicit entry coverage. A range must
            # cover the first instruction and yield exactly one location.
            if row.begin_offset < 0 or row.end_offset < 0:
                continue
            start, end = row.begin_offset, row.end_offset
            if not row.is_absolute:
                start += base
                end += base
            if start <= address < end:
                entries.append(_register(row.loc_expr, size))
    return entries[0] if len(entries) == 1 else None


class SysvEntryCarriers:
    """One entry-location scan per C or C++ unit with exports from its own ELF."""

    def __init__(self, elf: Any, dwarf: Any) -> None:
        self._elf = elf
        self._dwarf = dwarf
        self._exports: dict[int, tuple[str, ...]] | None = None
        self._parser: Any = None
        self._ambiguous: set[str] = set()

    def collect(self, unit: Any, carriers: dict[str, str]) -> None:
        root = unit.get_top_DIE()
        if attr_int(root, "DW_AT_language") not in _C_LINKAGE_LANGUAGES:
            return
        if self._exports is None:
            self._exports = default_export_names(self._elf)
            if self._exports:
                self._parser = LocationParser(self._dwarf.location_lists())
        if not self._exports:
            return
        for die in root.iter_children():
            if die.tag != "DW_TAG_subprogram" or not attr_bool(die, "DW_AT_external"):
                continue
            address = attr_int(die, "DW_AT_low_pc")
            name = attr_str(die, "DW_AT_linkage_name") or attr_str(die, "DW_AT_name")
            if (
                name not in self._exports.get(address, ())
                or "DW_AT_high_pc" not in die.attributes
                or attr_int(die, "DW_AT_calling_convention") not in (0, 1)
            ):
                continue
            parameter = next(iter(die.iter_children()), None)
            if (
                parameter is None
                or parameter.tag != "DW_TAG_formal_parameter"
                or attr_bool(parameter, "DW_AT_artificial")
            ):
                continue
            size = _floating_payload(parameter, unit)
            if not size:
                continue
            register = _entry_register(unit, parameter, address, size, self._parser)
            if register is None or name in self._ambiguous:
                continue
            if carriers.setdefault(name, register) != register:
                carriers.pop(name)
                self._ambiguous.add(name)


def diff_calling_conventions(
    old_meta: AdvancedDwarfMetadata,
    new_meta: AdvancedDwarfMetadata,
) -> tuple[list[tuple[str, str, str, str | None, str | None]], set[str]]:
    """Diff explicit DW_AT_calling_convention. Returns (results, already_reported_cc)."""
    results: list[tuple[str, str, str, str | None, str | None]] = []
    old_cc_keys = set(old_meta.calling_conventions)
    new_cc_keys = set(new_meta.calling_conventions)
    for fname in sorted(old_cc_keys & new_cc_keys):
        old_cc = _named_convention(old_meta.calling_conventions[fname])
        new_cc = _named_convention(new_meta.calling_conventions[fname])
        if old_cc != new_cc:
            results.append(
                (
                    "calling_convention_changed",
                    fname,
                    f"Calling convention changed: {fname} ({old_cc} → {new_cc})",
                    old_cc,
                    new_cc,
                )
            )
    for fname in sorted(
        old_meta.sysv_entry_carriers.keys() & new_meta.sysv_entry_carriers.keys()
    ):
        if _named_convention(
            old_meta.calling_conventions.get(fname, "normal")
        ) != _named_convention(new_meta.calling_conventions.get(fname, "normal")):
            continue
        old_register = old_meta.sysv_entry_carriers[fname]
        new_register = new_meta.sysv_entry_carriers[fname]
        if old_register != new_register:
            results.append(
                (
                    "calling_convention_changed",
                    fname,
                    f"First by-value aggregate at the entry of {fname} changed register "
                    f"from %{old_register} to %{new_register}.",
                    old_register,
                    new_register,
                )
            )
    already_reported_cc = {
        fname
        for fname in (old_cc_keys & new_cc_keys)
        if _named_convention(old_meta.calling_conventions[fname])
        != _named_convention(new_meta.calling_conventions[fname])
    }
    return results, already_reported_cc
