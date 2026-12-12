# SPDX-License-Identifier: Apache-2.0
"""Compiler-reported record layout beyond the flat virtual method list."""

from __future__ import annotations

from typing import NamedTuple

ARGUMENT_PASSING_KINDS = frozenset(
    {"can-pass-in-registers", "cannot-pass-in-registers", "never-pass-in-registers"}
)
VTABLE_NUMERIC_FIELDS = (
    "value",
    "this_adjustment",
    "return_adjustment",
    "this_vcall_offset",
    "return_vbase_offset",
    "this_vtordisp",
    "this_vbptr",
    "this_vbtable_offset",
    "return_vbptr",
    "return_vbtable_index",
)


class VirtualTableSlot(NamedTuple):
    slot_index: int
    kind: str
    target: str | None
    values: tuple[tuple[str, int], ...]


class VirtualTableGroup(NamedTuple):
    abi: str
    table_index: int
    address_point: int
    points: tuple[tuple[str | None, int], ...]
    slots: tuple[VirtualTableSlot, ...]


class NativeRecordLayout(NamedTuple):
    argument_passing: str | None
    virtual_base_offsets_bits: tuple[tuple[str, int], ...]
    vtable_groups: tuple[VirtualTableGroup, ...]
    data_size_bits: int | None
