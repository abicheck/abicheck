# SPDX-License-Identifier: Apache-2.0
"""Optional snapshot extension for native C++ record layout."""

from __future__ import annotations

from typing import Any

from ..model.native_record_layout import (
    ARGUMENT_PASSING_KINDS,
    VTABLE_NUMERIC_FIELDS,
    NativeRecordLayout,
    VirtualTableGroup,
    VirtualTableSlot,
)
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["NATIVE_RECORD_LAYOUT"]


def _pairs(rows: Any, *, optional_name: bool = False) -> tuple[tuple[Any, int], ...]:
    if not isinstance(rows, (list, tuple)):
        raise TypeError("expected native layout pairs")
    pairs = []
    for row in rows:
        match row:
            case [name, num] if type(num) is int and (
                isinstance(name, str) or (optional_name and name is None)
            ):
                pairs.append((name, num))
            case _:
                raise TypeError("invalid native layout pair")
    return tuple(pairs)


def _slot(row: Any) -> VirtualTableSlot:
    match row:
        case [index, str() as kind, target, values] if type(index) is int and (
            target is None or isinstance(target, str)
        ):
            pairs = _pairs(values)
            if all(key in VTABLE_NUMERIC_FIELDS for key, _ in pairs):
                return VirtualTableSlot(index, kind, target, pairs)
    raise TypeError("invalid native vtable slot")


def _group(row: Any) -> VirtualTableGroup:
    match row:
        case ["itanium" | "microsoft" as abi, index, address, points, slots] if (
            type(index) is int
            and type(address) is int
            and isinstance(slots, (list, tuple))
        ):
            return VirtualTableGroup(
                abi,
                index,
                address,
                _pairs(points, optional_name=True),
                tuple(map(_slot, slots)),
            )
    raise TypeError("invalid native vtable group")


def _records(value: Any) -> dict[str, NativeRecordLayout]:
    if not isinstance(value, dict):
        raise TypeError("expected native record layouts")
    records = {}
    for name, row in value.items():
        match row:
            case [None | str() as passing, bases, groups, data_size] if (
                isinstance(name, str)
                and (passing is None or passing in ARGUMENT_PASSING_KINDS)
                and isinstance(groups, (list, tuple))
                and (data_size is None or (type(data_size) is int and data_size >= 0))
            ):
                records[name] = NativeRecordLayout(
                    passing, _pairs(bases), tuple(map(_group, groups)), data_size
                )
            case _:
                raise TypeError("invalid native record layout")
    return records


NATIVE_RECORD_LAYOUT: ExtensionFact[dict[str, NativeRecordLayout]] = ExtensionFact(
    name="abicheck.native_record_layout",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="compiler record layout was not observed",
    owner="ADR-062",
    encode=_records,
    decode=_records,
)
