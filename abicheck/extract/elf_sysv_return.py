# SPDX-License-Identifier: Apache-2.0
"""Verify return-state effects of bounded straight-line AMD64 exports."""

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
from .elf_rdi_load import _executable_ranges
from .parse_failures import export_read_failed
from .sysv_return_instructions import MAX_BODY, return_state

log = logging.getLogger(__name__)


def read_sysv_return_states(
    elf: Any, dynsym: Any, meta: ElfMetadata
) -> dict[str, int] | None:
    if (
        dynsym is None
        or meta.machine != "EM_X86_64"
        or meta.elf_class != 64
        or meta.ei_data != "LSB"
        or meta.osabi not in BENIGN_OSABI
        or meta.is_pie
        or meta.interpreter
        or meta.has_textrel
        or export_read_failed()
    ):
        return None
    pending = {
        name: rows[0].size
        for name, rows in meta.symbol_aliases.items()
        if name
        and len(rows) == 1
        and 0 < rows[0].size <= MAX_BODY
        and rows[0].sym_type is SymbolType.FUNC
        and rows[0].binding is SymbolBinding.GLOBAL
        and rows[0].version_binding is ElfVersionBinding.UNVERSIONED
        and rows[0].is_default
        and not rows[0].version
    }
    if not pending:
        return None
    try:
        if elf.header.e_type != "ET_DYN":
            return None
        ranges = _executable_ranges(elf)
        states: dict[str, int] = {}
        for sym in symbols_of(dynsym):
            size = pending.pop(sym.name, None)
            if size is None:
                states.pop(sym.name, None)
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
                    elf.stream.seek(file_offset + addr - lo)
                    code = elf.stream.read(size)
                    if len(code) == size and (state := return_state(code)) is not None:
                        states[sym.name] = int(state)
                    break
        return states or None
    except Exception as exc:  # noqa: BLE001 - optional evidence
        log.debug("ELF SysV return state unavailable: %s", exc)
        return None
