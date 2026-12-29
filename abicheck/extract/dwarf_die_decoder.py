# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Decode a DIE from the section's bytes instead of through ``construct``.

``DIE._parse_DIE`` reads every attribute through a generic parser object and
several stream calls. This module compiles each unit's abbreviation once into
a list of steps and builds the same ``DIE`` with the same ``AttributeValue``
records. A form it does not know goes through pyelftools' own reader for that
one attribute; anything that fails is decoded again by ``DIE`` itself, so the
error a damaged entry raises is pyelftools'.
"""

from __future__ import annotations

import re
from typing import Any

from elftools.dwarf.die import DIE, AttributeValue

from ..model.execution_cache import reference_mode
from .dwarf_linked_forms import LINKED_FORM_PREFIX, ResolvedForm

_make = tuple.__new__
#: The record this module builds; another pyelftools may shape it differently.
_KNOWN_RECORD = AttributeValue._fields == (
    "name",
    "form",
    "value",
    "raw_value",
    "offset",
    "indirection_length",
)

# Kinds of step.
_INT = 0  # fixed width unsigned integer, value == raw
_STRP = 1  # offset into .debug_str
_FLAG = 2
_PRESENT = 3  # no bytes: a constant (value, raw)
_ULEB = 4
_CSTRING = 5
_RESOLVED = 6  # fixed width integer mapped by the linked view
_STOCK = 7  # pyelftools' reader

_WIDTHS = {
    "DW_FORM_data1": 1,
    "DW_FORM_data2": 2,
    "DW_FORM_data4": 4,
    "DW_FORM_data8": 8,
    "DW_FORM_ref1": 1,
    "DW_FORM_ref2": 2,
    "DW_FORM_ref4": 4,
    "DW_FORM_ref8": 8,
    "DW_FORM_ref_sig8": 8,
}
_LINKED_OFFSETS = frozenset(
    ("DW_FORM_GNU_strp_alt", "DW_FORM_strp_sup", "DW_FORM_GNU_ref_alt")
)

_Step = tuple[int, str, str, int, Any]


def _buffer(section: Any) -> bytes | None:
    """The section's bytes, shared with its in-memory stream."""
    read = getattr(getattr(section, "stream", None), "getvalue", None)
    return read() if read is not None else None


class DieDecoder:
    """Decodes the entries of one unit."""

    __slots__ = ("cu", "data", "end", "info", "order", "plans", "stream", "strings")

    def __init__(self, cu: Any, data: bytes, strings: bytes | None) -> None:
        self.cu = cu
        self.info = cu.dwarfinfo
        self.stream = self.info.debug_info_sec.stream
        self.data = data
        self.strings = strings
        self.end = int(cu.cu_offset) + int(cu.size)
        self.order: Any = "little" if self.info.config.little_endian else "big"
        self.plans: dict[int, tuple[str, bool, list[_Step]]] = {}

    def _plan(self, code: int) -> tuple[str, bool, list[_Step]]:
        cu = self.cu
        decl = cu.get_abbrev_table().get_abbrev(code)
        steps = [self._step(spec) for spec in decl["attr_spec"]]
        plan = self.plans[code] = (decl["tag"], decl.has_children(), steps)
        return plan

    def _step(self, spec: Any) -> _Step:
        name, form = spec.name, spec.form
        structs = self.cu.structs
        offset_size = 8 if structs.dwarf_format == 64 else 4
        width = _WIDTHS.get(form)
        if width is not None:
            return _INT, name, form, width, None
        if form == "DW_FORM_strp" and self.strings is not None:
            return _STRP, name, form, offset_size, None
        if form == "DW_FORM_sec_offset":
            return _INT, name, form, offset_size, None
        if form == "DW_FORM_addr":
            return _INT, name, form, int(structs.address_size), None
        if form == "DW_FORM_flag":
            return _FLAG, name, form, 1, None
        if form == "DW_FORM_flag_present":
            raw = structs.Dwarf_dw_form[form].parse_stream(self.stream)
            return _PRESENT, name, form, 0, (True, raw)
        if form == "DW_FORM_implicit_const":
            return _PRESENT, name, form, 0, (spec.value, spec.value)
        if form in ("DW_FORM_udata", "DW_FORM_ref_udata"):
            return _ULEB, name, form, 0, None
        if form == "DW_FORM_string":
            return _CSTRING, name, form, 0, None
        if form == "DW_FORM_indirect":
            raise ValueError(form)  # DIE's own reader
        reader = structs.Dwarf_dw_form[form]
        if isinstance(reader, ResolvedForm):
            written = form.removeprefix(LINKED_FORM_PREFIX)
            if written in _LINKED_OFFSETS or (
                written == "DW_FORM_ref_addr" and structs.dwarf_version != 2
            ):
                return _RESOLVED, name, form, offset_size, reader.resolve
        return _STOCK, name, form, 0, reader

    def decode(self, offset: int) -> Any:
        """The DIE at *offset*, equal to ``DIE(cu, stream, offset)``."""
        try:
            return self._decode(offset)
        except Exception:  # noqa: BLE001 - DIE reads it again and says what is wrong
            return DIE(self.cu, self.stream, offset)

    def _decode(self, offset: int) -> Any:
        data = self.data
        code = data[offset]
        pos = offset + 1
        if code & 0x80:
            code, pos = _uleb(data, offset)
        die = DIE.__new__(DIE)
        die.cu = self.cu
        die.dwarfinfo = self.info
        die.stream = self.stream
        die.offset = offset
        attributes: dict[str, Any] = {}
        die.attributes = attributes
        die.abbrev_code = code
        die._terminator = None
        die._parent = None
        if code == 0:
            die.tag = None
            die.has_children = None
            die.size = pos - offset
            return die
        plan = self.plans.get(code)
        if plan is None:
            plan = self._plan(code)
        die.tag, die.has_children, steps = plan
        order = self.order
        value: Any
        raw: Any
        for kind, name, form, width, extra in steps:
            at = pos
            if kind == _INT:
                pos += width
                value = raw = (
                    data[at] if width == 1 else int.from_bytes(data[at:pos], order)
                )
            elif kind == _STRP:
                pos += width
                raw = int.from_bytes(data[at:pos], order)
                strings = self.strings
                value = strings[raw : strings.index(0, raw)]  # type: ignore[union-attr, index]
            elif kind == _PRESENT:
                value, raw = extra
            elif kind == _RESOLVED:
                pos += width
                value = raw = extra(int.from_bytes(data[at:pos], order))
            elif kind == _ULEB:
                raw = data[at]
                pos += 1
                if raw & 0x80:
                    raw, pos = _uleb(data, at)
                value = raw
            elif kind == _FLAG:
                raw = data[at]
                pos += 1
                value = raw != 0
            elif kind == _CSTRING:
                pos = data.index(0, at) + 1
                value = raw = data[at : pos - 1]
            else:
                stream = self.stream
                stream.seek(at)
                raw = extra.parse_stream(stream)
                value = die._translate_attr_value(form, raw)
                pos = stream.tell()
            attributes[name] = _make(AttributeValue, (name, form, value, raw, at, 0))
        if pos > len(data):
            raise ValueError("the entry leaves its section")
        die.size = pos - offset
        return die


def _uleb(data: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7


def decoder_for(cu: Any) -> DieDecoder | None:
    """A decoder for *cu*, ``None`` when its section is not held in memory or
    this pyelftools has another attribute record."""
    data = _buffer(cu.dwarfinfo.debug_info_sec)
    if data is None or not _KNOWN_RECORD:
        return None
    return DieDecoder(cu, data, _buffer(cu.dwarfinfo.debug_str_sec))


def install_die_decoder(cu: Any) -> None:
    """Make *cu* build its entries with :class:`DieDecoder` and keep them by offset.

    pyelftools keeps them in two parallel sorted lists, inserting into and
    searching both for every entry. Reference mode keeps the stock path.
    """
    if reference_mode():
        return
    decoder = decoder_for(cu)
    if decoder is None:
        return
    dies: dict[int, Any] = {}
    decode, first, end = decoder.decode, int(cu.cu_die_offset), decoder.end
    top_die = cu.get_top_DIE
    stock_from_refaddr = cu.get_DIE_from_refaddr

    def _get_cached_DIE(offset: int) -> Any:
        die = dies.get(offset)
        if die is None:
            # The top entry is parsed first: indirect forms need its bases.
            top = top_die()
            die = top if offset == first else decode(offset)
            dies[offset] = die
        return die

    def get_DIE_from_refaddr(refaddr: int) -> Any:
        if first <= refaddr < end:
            return _get_cached_DIE(refaddr)
        return stock_from_refaddr(refaddr)

    cu._get_cached_DIE = _get_cached_DIE
    cu.get_DIE_from_refaddr = get_DIE_from_refaddr
    cu._abicheck_dies = dies
    cu._abicheck_children = {}
    cu._abicheck_unit_end = end


def unit_end(cu: Any) -> int:
    """The section offset just past *cu*."""
    known = getattr(cu, "__dict__", {}).get("_abicheck_unit_end")
    return known if known is not None else int(cu.cu_offset) + int(cu.size)


_LINKAGE_NAME = re.compile(rb"(?:\A|\x00)(_Z[^\x00]+)")


def linkage_name_strings(dwarf: Any) -> list[str]:
    """Every whole ``_Z`` string of the string tables *dwarf*'s units use."""
    linked = getattr(dwarf, "_abicheck_linked", None)
    tables = [getattr(r, "strings", b"") for r in getattr(linked, "_regions", ())]
    tables.append(_buffer(getattr(dwarf, "debug_str_sec", None)) or b"")
    names: dict[bytes, None] = {}
    for table in dict.fromkeys(tables):
        names.update(dict.fromkeys(_LINKAGE_NAME.findall(table)))
    return [n.decode("utf-8", errors="replace") for n in names]
