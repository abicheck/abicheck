# SPDX-License-Identifier: Apache-2.0
"""The address table of a DWARF 5 unit that does not say which one it uses.

Clang 8 with ``-g1`` gives a unit's addresses by index but omits
``DW_AT_addr_base``. Objects contribute their ``.debug_addr`` tables in the
order of their units, so the tables no other unit names belong, in order, to
the units that name none. When the counts differ the pairing is unknown and
the reader reports the unit as unreadable, as before.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from copy import copy
from typing import Any

from elftools.common.exceptions import DWARFError
from elftools.common.utils import preserve_stream_pos
from elftools.dwarf.die import DIE

log = logging.getLogger(__name__)

BASE = "DW_AT_addr_base"


class Table(int):
    """Where the entries of an address table begin, and where they end."""

    end: int

    def entry(self, data: bytes, index: int, width: int) -> bytes:
        """The bytes of entry *index*; empty outside this table."""
        at = self + index * width
        return data[at : at + width] if self <= at <= self.end - width else b""


def table_bases(data: bytes, order: Any) -> list[Table]:
    """Where the entries of each DWARF 5 table in ``.debug_addr`` begin."""
    bases: list[Table] = []
    at = 0
    while at < len(data):
        wide = data[at : at + 4] == b"\xff" * 4
        start, width = (at + 4, 8) if wide else (at, 4)
        length = int.from_bytes(data[start : start + width], order)
        body = start + width
        version = int.from_bytes(data[body : body + 2], order)
        if version != 5 or length < 4 or body + length > len(data):
            raise ValueError(f"no DWARF 5 address table at {at}")
        at = body + length
        bases.append(Table(body + 4))
        bases[-1].end = at
    return bases


def pair_bases(
    data: bytes,
    order: Any,
    named: set[int],
    indexing: list[int],
    others: Iterable[int] = (),
) -> dict[int, Table]:
    """The table of each unit that names none; empty when that is unknown.

    *indexing* units certainly have a table. *others* may have one, for a range
    list that indexes it: then every one of them does, or the count is off.
    """
    free = [base for base in table_bases(data, order) if base not in named]
    for units in (indexing, sorted({*indexing, *others})):
        if len(units) == len(free):
            return dict(zip(units, free, strict=True))
    return {}


class AddressIndex(int):
    """A raw attribute value that indexes an address table."""


def tops_bases(
    data: bytes, order: Any, tops: Iterable[tuple[int, dict[str, Any]]]
) -> dict[int, Table]:
    """:func:`pair_bases` over ``(unit offset, raw top attributes)``."""
    indexing: list[int] = []
    others: list[int] = []
    named: set[int] = set()
    for offset, top in tops:
        if BASE in top:
            named.add(int(top[BASE]))
        elif any(isinstance(value, AddressIndex) for value in top.values()):
            indexing.append(offset)
        else:
            others.append(offset)
    try:
        return pair_bases(data, order, named, indexing, others)
    except ValueError as exc:
        log.debug("address tables not paired with units: %s", exc)
        return {}


def _unit_bases(info: Any) -> dict[int, Table]:
    """The table of each unit that names none, by unit offset."""
    data = info.debug_addr_sec.stream.getvalue()
    order = "little" if info.config.little_endian else "big"
    return tops_bases(data, order, _raw_tops(info))


def _raw_tops(info: Any) -> Iterable[tuple[int, dict[str, Any]]]:
    for cu in info.iter_CUs():
        if cu["version"] < 5:
            continue
        # Parsed through a bare copy: a unit whose top entry is known translates
        # the indexes, and the unit itself would keep them untranslated.
        bare = copy(cu)
        bare._dielist, bare._diemap = [], []
        top = DIE(bare, info.debug_info_sec.stream, cu.cu_die_offset)
        yield (
            cu.cu_offset,
            {
                name: AddressIndex(attr.raw_value)
                if attr.form.startswith("DW_FORM_addrx")
                else attr.raw_value
                for name, attr in top.attributes.items()
            },
        )


def install_address_bases(info: Any) -> Any:
    """Let *info* read the addresses of units without ``DW_AT_addr_base``."""
    if info.debug_addr_sec is None:
        return info
    stock = info.get_addr
    found: dict[int, Table] | None = None

    def get_addr(cu: Any, index: int) -> int:
        nonlocal found
        try:
            return int(stock(cu, index))
        except DWARFError:
            if found is None:
                found = {}
                try:
                    # The caller is halfway through an entry of this stream.
                    with preserve_stream_pos(info.debug_info_sec.stream):
                        found = _unit_bases(info)
                except Exception as exc:  # noqa: BLE001 - stays unreadable
                    log.debug("address tables not paired with units: %s", exc)
            if cu.cu_offset not in found:
                raise
            width = cu["address_size"]
            data = info.debug_addr_sec.stream.getvalue()
            entry = found[cu.cu_offset].entry(data, index, width)
            if len(entry) != width:
                raise
            return int.from_bytes(
                entry, "little" if info.config.little_endian else "big"
            )

    info.get_addr = get_addr
    return info
