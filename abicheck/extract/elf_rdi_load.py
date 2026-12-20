# SPDX-License-Identifier: Apache-2.0
"""Exact byte displacements of short x86-64 load-and-return exports.

Only the instruction sequence is a binary observation. In particular it
does not identify an argument, a field, or a build flag. This reader never
executes provider code and needs neither section names nor a disassembler.
"""

from __future__ import annotations

import logging
from typing import Any

from ..model.elf_facts import (
    BENIGN_OSABI,
    ElfMetadata,
    ElfVersionBinding,
    SymbolBinding,
    SymbolType,
)
from .elf_bulk_entries import symbols_of
from .parse_failures import export_read_failed

log = logging.getLogger(__name__)

_ENDBR64 = b"\xf3\x0f\x1e\xfa"
_BODY_SIZES = (4, 7, 8, 11)
_PF_X, _PF_W = 1, 2


def _displacement(code: bytes) -> int | None:
    """[endbr64] mov disp8/disp32(%rdi), %eax followed immediately by ret."""
    body = code.removeprefix(_ENDBR64)
    if not body.endswith(b"\xc3"):
        return None
    if (len(body), body[:2]) not in ((4, b"\x8b\x47"), (7, b"\x8b\x87")):
        return None
    offset = int.from_bytes(body[2:-1], "little", signed=True)
    return offset if offset > 0 else None


def _executable_ranges(elf: Any) -> list[tuple[int, int, int]]:
    """Disjoint executable PT_LOAD file ranges and their file offsets."""
    # Bound the per-symbol mapping work even for a crafted program table.
    if elf.num_segments() > 128:
        return []
    ranges = []
    previous_end = 0
    for seg in elf.iter_segments(type="PT_LOAD"):
        start, size, offset = seg["p_vaddr"], seg["p_filesz"], seg["p_offset"]
        # PT_LOAD entries must be in ascending address order. An overlap
        # (including zero-fill) would make the memory image ambiguous.
        if (
            start < previous_end
            or size > seg["p_memsz"]
            or offset + size > elf.stream_len
            or start + seg["p_memsz"] > 1 << 64
        ):
            return []
        previous_end = start + seg["p_memsz"]
        if seg["p_flags"] & (_PF_X | _PF_W) == _PF_X:
            ranges.append((start, start + size, offset))
    return ranges


def read_rdi_load32_offsets(
    elf: Any, dynsym: Any, meta: ElfMetadata
) -> dict[str, int] | None:
    """Read only complete, uniquely named, unversioned strong function bodies."""
    if (
        dynsym is None
        or meta.machine != "EM_X86_64"
        or meta.elf_class != 64
        or meta.ei_data != "LSB"
        or meta.osabi not in BENIGN_OSABI
        or meta.is_pie
        or meta.has_textrel
        or export_read_failed()
    ):
        return None
    pending = {
        s.name: s.size
        for s in meta.symbols
        if s.size in _BODY_SIZES
        and s.sym_type is SymbolType.FUNC
        and s.binding is SymbolBinding.GLOBAL
        and s.version_binding is ElfVersionBinding.UNVERSIONED
        and s.is_default
        and not s.version
        and s.name
    }
    if not pending:
        return None
    try:
        if elf.header.e_type != "ET_DYN":
            return None
        ranges = _executable_ranges(elf)
        if not ranges:
            return None
        offsets: dict[str, int] = {}
        # Same cached symbol table used for export and version correlation.
        for sym in symbols_of(dynsym):
            size = pending.pop(sym.name, None)
            if size is None:
                # A second occurrence makes bare-name attribution unsafe.
                offsets.pop(sym.name, None)
                continue
            entry = sym.entry
            index = entry.st_shndx
            if (
                not isinstance(index, int)
                or not 0 < index < 0xFF00
                or entry.st_size != size
            ):
                continue
            addr = entry.st_value
            for lo, hi, file_offset in ranges:
                if lo <= addr and addr + size <= hi:
                    elf.stream.seek(file_offset + (addr - lo))
                    code = elf.stream.read(size)
                    if len(code) == size and (disp := _displacement(code)) is not None:
                        offsets[sym.name] = disp
                    break
        return offsets or None
    except Exception as exc:  # noqa: BLE001 - unobserved optional instruction evidence
        log.debug("ELF load displacements unavailable: %s", exc)
        return None
