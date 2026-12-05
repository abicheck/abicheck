# SPDX-License-Identifier: Apache-2.0
"""pyelftools symbol and relocation entries, decoded in one bulk read.

pyelftools parses every ``Elf_Sym`` and ``Elf_Rel``/``Elf_Rela`` record
through ``construct``: a parse tree walk and a ``Container`` per field, per
entry. A binary-only dump of ``libclang-cpp.so.18.1`` (39k dynamic symbols,
227k dynamic relocations) spent 31 of its 70 profiled seconds there, because
five readers walked ``.dynsym`` and three walked ``.rela.dyn``, each through
its own per-entry parse.

:func:`symbols_of` and :func:`relocations_of` decode the whole table with
one ``struct.Struct.iter_unpack`` and build the **same** objects pyelftools
returns -- ``Symbol``/``Relocation`` around a ``Container`` whose enum fields
are mapped through pyelftools' own enum tables, unknown values staying raw
integers as its ``Enum(..., _default_=Pass)`` leaves them -- so a caller
cannot tell the paths apart (``tests/test_elf_bulk_entries.py`` compares
them entry by entry on real libraries). The result is cached on the section
object, so it lives exactly as long as the ``ELFFile`` that owns it.

Anything outside the fixed layouts this module has been shown to decode
identically uses pyelftools' own reader: an entry size that disagrees with
the class, a partial table, a failed read, an oversized table, and MIPS64's
split ``r_info`` layout.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from elftools.construct.lib.container import Container
from elftools.elf import enums as e
from elftools.elf.relocation import Relocation
from elftools.elf.sections import Symbol

from .elf_string_table import buffered_string_table, string_table_of

__all__ = ["MAX_BULK_TABLE_BYTES", "relocations_of", "symbol_at", "symbols_of"]

#: Largest table decoded in one read, so a corrupt ``sh_size`` cannot turn a
#: parse into an arbitrary allocation.
MAX_BULK_TABLE_BYTES = 256 * 1024 * 1024

_SYMBOLS_ATTR = "_abicheck_walked_symbols"
_RELOCATIONS_ATTR = "_abicheck_walked_relocations"

# Field order as each class stores it: ELF32 puts value/size before info.
_SYM_FORMATS = {
    (64, True): "<IBBHQQ",
    (64, False): ">IBBHQQ",
    (32, True): "<IIIBBH",
    (32, False): ">IIIBBH",
}
_SYM_SIZES = {64: 24, 32: 16}
# (elfclass, is_rela) -> (format letters after the endianness, entry size)
_REL_FORMATS = {
    (64, True): ("QQq", 24),
    (64, False): ("QQ", 16),
    (32, True): ("IIi", 12),
    (32, False): ("II", 8),
}


def _decoder(mapping: Mapping[str, Any]) -> dict[int, Any]:
    """Value -> name, built the way ``construct``'s ``Enum`` builds it (the
    last name for a shared value wins)."""
    return {v: k for k, v in mapping.items() if k != "_default_"}


_BIND = _decoder(e.ENUM_ST_INFO_BIND)
_TYPE = _decoder(e.ENUM_ST_INFO_TYPE)
_LOCAL = _decoder(e.ENUM_ST_LOCAL)
_VISIBILITY = _decoder(e.ENUM_ST_VISIBILITY)
_SHNDX = _decoder(e.ENUM_ST_SHNDX)


def symbols_of(section: Any) -> Iterator[Any]:
    """``section.iter_symbols()``, decoded at most once per section object.

    The bulk path builds the full list before yielding. The pyelftools path
    stays lazy on its first walk, so a table that fails part-way raises at
    the same entry as before, and it is cached only once that walk completes.
    """
    cached = getattr(section, _SYMBOLS_ATTR, None)
    if type(cached) is list:  # only what this module stored, never a stand-in
        yield from cached
        return
    bulk = _bulk_symbols(section)
    if bulk is not None:
        setattr(section, _SYMBOLS_ATTR, bulk)
        yield from bulk
        return
    walked: list[Any] = []
    for sym in section.iter_symbols():
        walked.append(sym)
        yield sym
    setattr(section, _SYMBOLS_ATTR, walked)


def relocations_of(section: Any) -> Iterable[Any]:
    """``section.iter_relocations()``, bulk-decoded once per section object.

    A table the bulk path declines (oversized, MIPS64, unreadable) stays a
    lazy pyelftools walk and is not cached: materializing it would bound
    nothing the byte cap exists to bound, and would stop a caller that
    returns at its first match from returning early.
    """
    cached = getattr(section, _RELOCATIONS_ATTR, None)
    if type(cached) is list:
        return cached
    bulk = _bulk_relocations(section)
    if bulk is None:
        return section.iter_relocations()  # type: ignore[no-any-return]
    setattr(section, _RELOCATIONS_ATTR, bulk)
    return bulk


def _table_bytes(section: Any, entsize: int) -> bytes | None:
    """The section's whole table, or ``None`` when it is not a plain array of
    *entsize*-byte records that reads back in full."""
    try:
        if int(section["sh_entsize"]) != entsize:
            return None
        offset = int(section["sh_offset"])
        size = int(section["sh_size"])
        stream = section.stream
    except Exception:  # noqa: BLE001 - a malformed header stays on pyelftools
        return None
    if size < 0 or size > MAX_BULK_TABLE_BYTES or size % entsize:
        return None
    try:
        stream.seek(offset)
        blob = stream.read(size)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(blob, bytes) or len(blob) != size:
        return None
    return blob


def _layout(section: Any) -> tuple[int, bool] | None:
    try:
        elffile = section.elffile
        return int(elffile.elfclass), bool(elffile.little_endian)
    except Exception:  # noqa: BLE001
        return None


def _bulk_symbols(section: Any) -> list[Any] | None:
    layout = _layout(section)
    fmt = _SYM_FORMATS.get(layout) if layout else None
    strtab = string_table_of(section)
    if fmt is None or layout is None or strtab is None:
        return None
    elfclass = layout[0]
    blob = _table_bytes(section, _SYM_SIZES[elfclass])
    if blob is None:
        return None
    out: list[Any] = []
    with buffered_string_table(strtab):
        get_string = strtab.get_string
        for record in struct.Struct(fmt).iter_unpack(blob):
            if elfclass == 64:
                st_name, info, other, shndx, value, size = record
            else:
                st_name, value, size, info, other, shndx = record
            entry = Container(
                st_name=st_name,
                st_info=Container(
                    bind=_BIND.get(info >> 4, info >> 4),
                    type=_TYPE.get(info & 0xF, info & 0xF),
                ),
                st_other=Container(
                    local=_LOCAL.get(other >> 5, other >> 5),
                    visibility=_VISIBILITY.get(other & 0x7, other & 0x7),
                ),
                st_shndx=_SHNDX.get(shndx, shndx),
                st_value=value,
                st_size=size,
            )
            out.append(Symbol(entry, get_string(st_name)))
    return out


def _bulk_relocations(section: Any) -> list[Any] | None:
    layout = _layout(section)
    if layout is None:
        return None
    elfclass, little = layout
    try:
        is_rela = section["sh_type"] == "SHT_RELA"
        if not is_rela and section["sh_type"] != "SHT_REL":
            return None
        elffile = section.elffile
        if elfclass == 64 and elffile["e_machine"] == "EM_MIPS":
            return None  # MIPS64 splits r_info into four fields
    except Exception:  # noqa: BLE001
        return None
    letters, entsize = _REL_FORMATS[(elfclass, is_rela)]
    blob = _table_bytes(section, entsize)
    if blob is None:
        return None
    unpacker = struct.Struct(("<" if little else ">") + letters)
    shift, mask = (32, 0xFFFFFFFF) if elfclass == 64 else (8, 0xFF)
    sym_mask = 0xFFFFFFFF if elfclass == 64 else 0xFFFFFF
    out: list[Any] = []
    for record in unpacker.iter_unpack(blob):
        r_offset, r_info = record[0], record[1]
        fields = {
            "r_offset": r_offset,
            "r_info": r_info,
            "r_info_sym": (r_info >> shift) & sym_mask,
            "r_info_type": r_info & mask,
        }
        if is_rela:
            fields["r_addend"] = record[2]
        out.append(Relocation(Container(**fields), elffile))
    return out


def symbol_at(section: Any, index: int) -> Any:
    """``section.get_symbol(index)``, served from the decoded table."""
    walked = getattr(section, _SYMBOLS_ATTR, None)
    if type(walked) is not list:
        # Decode in bulk when the layout allows; otherwise read just this
        # entry rather than walking the whole table through pyelftools.
        walked = _bulk_symbols(section)
        if walked is not None:
            setattr(section, _SYMBOLS_ATTR, walked)
    if walked is not None and 0 <= index < len(walked):
        return walked[index]
    return section.get_symbol(index)
