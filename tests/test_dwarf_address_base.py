# SPDX-License-Identifier: Apache-2.0
"""Units that index ``.debug_addr`` without naming their table (Clang 8 ``-g1``)."""

from __future__ import annotations

import pytest

from abicheck.extract.dwarf_address_base import (
    AddressIndex,
    pair_bases,
    table_bases,
    tops_bases,
)
from abicheck.extract.dwarf_from_sections import dwarf_info
from abicheck.extract.dwarf_producer import read_cu_units


def _table(*addresses: int, wide: bool = False, order: str = "little") -> bytes:
    body = (5).to_bytes(2, order) + b"\x08\0"  # type: ignore[arg-type]
    body += b"".join(a.to_bytes(8, order) for a in addresses)  # type: ignore[arg-type]
    size = len(body).to_bytes(8 if wide else 4, order)  # type: ignore[arg-type]
    return (b"\xff" * 4 if wide else b"") + size + body


@pytest.mark.parametrize("order", ["little", "big"])
@pytest.mark.parametrize("wide", [False, True])
@pytest.mark.parametrize("counts", [(1,), (1, 1, 1), (3, 1, 2)])
def test_each_table_is_found(order: str, wide: bool, counts: tuple[int, ...]) -> None:
    data = b"".join(
        _table(*(100 * n + i for i in range(count)), wide=wide, order=order)
        for n, count in enumerate(counts)
    )
    bases = table_bases(data, order)
    read = [int.from_bytes(data[b : b + 8], order) for b in bases]  # type: ignore[arg-type]
    assert read == [100 * n for n in range(len(counts))]


@pytest.mark.parametrize("named_at", [0, 1, 2])
def test_a_table_another_unit_names_is_not_handed_out(named_at: int) -> None:
    data = _table(1) + _table(2, 3) + _table(4)
    bases = table_bases(data, "little")
    tops = [
        (
            unit,
            {"DW_AT_addr_base": base}
            if unit == named_at
            else {"DW_AT_low_pc": AddressIndex(0)},
        )
        for unit, base in enumerate(bases)
    ]
    expected = {u: b for u, b in enumerate(bases) if u != named_at}
    assert tops_bases(data, "little", tops) == expected


@pytest.mark.parametrize("silent", [[], [0], [0, 1, 2]])
def test_a_count_that_differs_pairs_nothing(silent: list[int]) -> None:
    assert pair_bases(_table(1) + _table(2), "little", set(), silent) == {}


@pytest.mark.parametrize("data", [b"\0" * 16, _table(1)[:-1], b"\x0c\0\0\0\4\0\x08\0"])
def test_a_section_that_is_no_dwarf5_table_pairs_nothing(data: bytes) -> None:
    with pytest.raises(ValueError):
        table_bases(data, "little")
    top = {"DW_AT_low_pc": AddressIndex(0)}
    assert tops_bases(data, "little", [(0, top)]) == {}


def _library(units: int) -> dict[str, tuple[int, bytes]]:
    """*units* version 5 units: an indexed low_pc, a length, no address base."""
    abbrev = bytes([1, 0x11, 0, 0x11, 0x1B, 0x12, 0x06, 0, 0, 0])
    unit = (5).to_bytes(2, "little") + bytes([1, 8]) + bytes(4)
    unit += bytes([1, 0]) + (0x10).to_bytes(4, "little")
    info = (len(unit).to_bytes(4, "little") + unit) * units
    tables = b"".join(_table(0x1000 * (n + 1)) for n in range(units))
    return {
        "debug_info": (0, info),
        "debug_abbrev": (0, abbrev),
        "debug_addr": (0, tables),
        "debug_str": (0, b"\0"),
    }


@pytest.mark.parametrize("units", [1, 2, 5])
def test_every_unit_reads_its_own_addresses(units: int) -> None:
    sections = _library(units)
    info = dwarf_info(sections, arch="x64", address_size=8)
    ranges = read_cu_units(info).code_ranges
    assert ranges == [(0x1000 * (n + 1), 0x1000 * (n + 1) + 0x10) for n in range(units)]


def test_an_unpaired_unit_stays_unreadable() -> None:
    sections = _library(2)
    sections["debug_addr"] = (0, _table(0x1000))
    info = dwarf_info(sections, arch="x64", address_size=8)
    assert read_cu_units(info).code_ranges is None


@pytest.mark.parametrize("beside", [False, True])
def test_an_index_past_its_own_table_reads_no_other(beside: bool) -> None:
    """The second table's header lies where a second entry of the first would."""
    sections = _library(2)
    offset, abbrev = sections["debug_abbrev"]
    code = sections["debug_info"][1]
    first = code.index(b"\1\0" + (0x10).to_bytes(4, "little"))
    broken = code[: first + 1] + b"\1" + code[first + 2 :]
    if beside:  # a type unit makes the linked reader answer
        body = (5).to_bytes(2, "little") + bytes([2, 8]) + bytes(4)
        body += b"signatur" + (24).to_bytes(4, "little") + bytes([2])
        broken = len(body).to_bytes(4, "little") + body + broken
        abbrev = abbrev[:-1] + bytes([2, 0x41, 0, 0, 0, 0])
    sections["debug_info"] = (0, broken)
    sections["debug_abbrev"] = (offset, abbrev)
    info = dwarf_info(sections, arch="x64", address_size=8)
    assert read_cu_units(info).code_ranges is None


def test_a_unit_whose_range_list_indexes_a_table_keeps_the_order() -> None:
    data = _table(1) + _table(2) + _table(3)
    index = {"DW_AT_low_pc": AddressIndex(0)}
    tops = [(0, index), (10, {"DW_AT_ranges": 0}), (20, index)]
    bases = table_bases(data, "little")
    assert tops_bases(data, "little", tops) == dict(zip((0, 10, 20), bases))
    # One unit without code among several with range lists: nothing is certain.
    assert tops_bases(data, "little", [*tops, (30, {})]) == {}


@pytest.mark.parametrize("units", [1, 3])
@pytest.mark.parametrize("paired", [True, False])
def test_units_beside_a_type_unit_read_the_same(units: int, paired: bool) -> None:
    sections = _library(units)
    abbrev = sections["debug_abbrev"][1][:-1] + bytes([2, 0x41, 0, 0, 0, 0])
    body = (5).to_bytes(2, "little") + bytes([2, 8]) + bytes(4)
    body += b"signatur" + (24).to_bytes(4, "little") + bytes([2])
    type_unit = len(body).to_bytes(4, "little") + body
    sections["debug_info"] = (0, type_unit + sections["debug_info"][1])
    sections["debug_abbrev"] = (0, abbrev)
    if not paired:
        extra = _table(0x9000) + _table(0xA000) + _table(0xB000)
        sections["debug_addr"] = (0, sections["debug_addr"][1] + extra)
    info = dwarf_info(sections, arch="x64", address_size=8)
    assert info._abicheck_linked is not None
    ranges = read_cu_units(info).code_ranges
    expected = [(0x1000 * (n + 1), 0x1000 * (n + 1) + 0x10) for n in range(units)]
    assert ranges == (expected if paired else None)
