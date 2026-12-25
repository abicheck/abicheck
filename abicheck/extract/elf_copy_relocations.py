# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""The library objects an ELF executable holds a copy of.

An executable that names a library's data object directly gets space for the
object in its own image, and a COPY relocation that fills the space from the
library at start-up. Its dynamic symbol table then *defines* the object, so the
import does not show as an undefined symbol, although the executable fixed the
object's size and layout when it was linked.
"""

from __future__ import annotations

from typing import Any

from .elf_bulk_entries import relocations_of

__all__ = ["copied_symbol_indices"]

#: The COPY relocation type of each processor supplement.
_COPY_TYPE = {
    "EM_386": 5,
    "EM_X86_64": 5,
    "EM_ARM": 20,
    "EM_AARCH64": 1024,
    "EM_RISCV": 4,
    "EM_LOONGARCH": 4,
    "EM_PPC": 19,
    "EM_PPC64": 19,
    "EM_S390": 9,
    "EM_SPARC": 19,
    "EM_SPARC32PLUS": 19,
    "EM_SPARCV9": 19,
    "EM_MIPS": 126,
}


def copied_symbol_indices(elf: Any) -> frozenset[int]:
    """Indices in ``.dynsym`` of the symbols *elf* copies from a library."""
    from elftools.elf.relocation import RelocationSection

    copy_type = _COPY_TYPE.get(elf.header.e_machine)
    if copy_type is None or elf.header.e_type == "ET_REL":
        return frozenset()
    return frozenset(
        int(rel["r_info_sym"])
        for section in elf.iter_sections()
        if isinstance(section, RelocationSection)
        and elf.get_section(section["sh_link"]).name == ".dynsym"
        for rel in relocations_of(section)
        if rel["r_info_type"] == copy_type
    )
