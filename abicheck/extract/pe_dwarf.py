# SPDX-License-Identifier: Apache-2.0
"""DWARF a MinGW or Cygwin toolchain embeds in a PE image.

GCC and clang targeting ``*-w64-mingw32`` keep DWARF in ``.debug_*`` sections of
the DLL itself. Their names do not fit a section header's eight bytes, so the
header holds ``/N``, an offset into the COFF string table.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, BinaryIO

from .dwarf_from_sections import SECTIONS, dwarf_info

__all__ = ["embeds_dwarf", "read_pe_dwarf"]

#: IMAGE_FILE_MACHINE_* -> (the architecture's name here, address size). The
#: Windows names keep the System V calling-convention model off PE images.
_MACHINES = {
    0x014C: ("win32", 4),
    0x8664: ("win64", 8),
    0xAA64: ("aarch64", 8),
}
_SECTION = 40
_LONGEST_NAME = 32


def embeds_dwarf(path: Path) -> bool:
    """Whether *path* is a PE image that lists a ``.debug_info`` section."""
    try:
        with path.open("rb") as image:
            return "debug_info" in _sections(image)[1]
    except (OSError, ValueError, struct.error):
        return False


def read_pe_dwarf(path: Path) -> tuple[Any, str] | None:
    """``(DWARFInfo, architecture)``, or ``None`` when *path* embeds no DWARF.

    Raises ``ValueError`` or ``struct.error`` for a malformed image.
    """
    with path.open("rb") as image:
        machine, listed = _sections(image)
        sections = {}
        for name, (address, offset, size) in listed.items():
            image.seek(offset)
            sections[name] = (address, image.read(size))
            if len(sections[name][1]) != size:
                raise ValueError(f".{name} runs past the image")
    if not sections.get("debug_info", (0, b""))[1]:
        return None
    arch, address_size = _MACHINES.get(machine, ("unknown", 8))
    return dwarf_info(sections, arch=arch, address_size=address_size, path=path), arch


def _sections(image: BinaryIO) -> tuple[int, dict[str, tuple[int, int, int]]]:
    """The machine, and ``name -> (address, offset, size)`` of DWARF sections."""
    (coff,) = struct.unpack("<I", _at(image, 0x3C, 4))
    if _at(image, coff, 4) != b"PE\0\0":
        raise ValueError("no PE signature")
    machine, count, _time, symbols, symbol_count, optional, _flags = struct.unpack(
        "<HHIIIHH", _at(image, coff + 4, 20)
    )
    strings = symbols + symbol_count * 18 if symbols else 0
    headers = _at(image, coff + 24 + optional, count * _SECTION)
    found = {}
    for entry in range(0, len(headers), _SECTION):
        name = _name(image, headers[entry : entry + 8].rstrip(b"\0"), strings)
        if name in SECTIONS:
            virtual_size, address, size, offset = struct.unpack_from(
                "<IIII", headers, entry + 8
            )
            found[name] = (address, offset, min(virtual_size or size, size))
    return machine, found


def _at(image: BinaryIO, offset: int, size: int) -> bytes:
    image.seek(offset)
    data = image.read(size)
    if len(data) != size:
        raise ValueError("truncated PE image")
    return data


def _name(image: BinaryIO, raw: bytes, strings: int) -> str:
    if raw[:1] == b"/" and raw[1:].isdigit() and strings:
        image.seek(strings + int(raw[1:]))
        raw = image.read(_LONGEST_NAME).partition(b"\0")[0]
    return raw.decode("ascii", "replace").removeprefix(".")
