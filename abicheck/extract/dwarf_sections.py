# SPDX-License-Identifier: Apache-2.0
"""Read the raw bytes of a DWARF section, whatever compression it carries.

pyelftools inflates ``ELFCOMPRESS_ZLIB`` and ``.zdebug_*`` only. GCC 13+,
clang 16+ and every current linker also write ``ELFCOMPRESS_ZSTD``
(``-gz=zstd``), which it refuses, so a library built that way had no readable
DWARF at all. :func:`decode_zstd_sections` teaches one ``ELFFile`` to inflate
it; :func:`section_bytes` reads any section by name for the split-DWARF and
supplementary-file readers (:mod:`abicheck.extract.dwarf_linked`).
"""

from __future__ import annotations

import io
import zlib
from typing import Any

import zstandard

__all__ = ["decode_zstd_sections", "every_section_bytes", "section_bytes"]

_ELFCOMPRESS_ZSTD = 2
_ZDEBUG_HEADER = 12  # b"ZLIB" + big-endian 64-bit size


def _is_zstd(section: Any) -> bool:
    kind = getattr(section, "_compression_type", None)
    return bool(getattr(section, "compressed", False)) and kind in (
        _ELFCOMPRESS_ZSTD,
        "ELFCOMPRESS_ZSTD",
    )


def _inflate_zstd(section: Any) -> bytes:
    """The section's inflated bytes; a size that disagrees with its header raises.

    A linker that compresses in shards (lld) writes several frames, so the
    reader continues across frame boundaries.
    """
    header_size = 24 if section.elffile.elfclass == 64 else 12
    section.stream.seek(section["sh_offset"] + header_size)
    packed = section.stream.read(section["sh_size"] - header_size)
    expected = int(section.data_size)
    reader = zstandard.ZstdDecompressor().stream_reader(
        io.BytesIO(packed), read_across_frames=True
    )
    data = reader.read(expected + 1)
    if len(data) != expected:
        raise ValueError(
            f"{section.name}: zstd data inflates to {len(data)} bytes, "
            f"header says {expected}"
        )
    return data


def decode_zstd_sections(elf: Any) -> Any:
    """Make every section *elf* returns by name inflate zstd; returns *elf*."""
    lookup = getattr(elf, "get_section_by_name", None)
    if lookup is None or getattr(elf, "_abicheck_zstd", False):
        return elf

    def get_section_by_name(name: str) -> Any:
        section = lookup(name)
        if section is not None and _is_zstd(section):
            section.data = lambda: _inflate_zstd(section)
        return section

    elf.get_section_by_name = get_section_by_name
    elf._abicheck_zstd = True
    return elf


def section_bytes(elf: Any, name: str) -> bytes:
    """Bytes of section *name* (``.debug_x``), inflated; ``b""`` when absent."""
    section = decode_zstd_sections(elf).get_section_by_name(name)
    if section is not None:
        return bytes(section.data())
    legacy = elf.get_section_by_name(f".z{name[1:]}")
    if legacy is None:
        return b""
    data = bytes(legacy.data())
    if data[:4] != b"ZLIB":
        raise ValueError(f"{legacy.name}: not a ZLIB section")
    expected = int.from_bytes(data[4:_ZDEBUG_HEADER], "big")
    inflated = zlib.decompressobj().decompress(data[_ZDEBUG_HEADER:], expected + 1)
    if len(inflated) != expected:
        raise ValueError(f"{legacy.name}: size disagrees with its header")
    return inflated


def every_section_bytes(elf: Any, name: str) -> bytes:
    """Every section called *name*, joined in file order.

    A ``.dwo`` is an object file: each type unit sits in a COMDAT section of
    its own, all under one name.
    """
    found = [s for s in elf.iter_sections() if s.name == name]
    if len(found) < 2:
        return section_bytes(elf, name)
    return b"".join(_inflate_zstd(s) if _is_zstd(s) else bytes(s.data()) for s in found)
