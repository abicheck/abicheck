# SPDX-License-Identifier: Apache-2.0
"""Exports whose code debug info describes under another function's name.

``.symver f_v2,f@@V2`` and ``int f(int) __attribute__((alias("f_impl")))`` give
the code of one function a second dynamic name. DWARF has one entry, under the
name the source gave the definition, and a caller of ``f`` runs that code. The
entry's address says which exports it describes.

Only C names are bound. A mangled name states its own parameters, and a member
function's entry lists a ``this`` that a C declaration would not have.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from ..dwarf_utils import attr_int
from ..model import Function
from .dwarf_member_slots import MemberSlots
from .elf_bulk_entries import symbols_of
from .elf_symbol_versions import decode_versym

__all__ = ["C_LANGUAGES", "ExportBindings", "default_export_names"]

#: ``DW_LANG_C89``, ``C``, ``C99``, ``C11``, ``C17`` and ``C23``.
C_LANGUAGES = frozenset({0x01, 0x02, 0x0C, 0x1D, 0x2C, 0x3E})


def default_export_names(elf: ELFFile) -> dict[int, tuple[str, ...]]:
    """Defined function names bound by a new C link at each address."""
    found: dict[int, tuple[str, ...]] = {}
    try:
        thumb = elf["e_machine"] == "EM_ARM"
        symbols = list(symbols_of(elf.get_section_by_name(".dynsym")))
        section = elf.get_section_by_name(".gnu.version")
        versions = section and decode_versym(section, len(symbols))
        if section is not None and versions is None:
            return {}  # which name is the default one is unknown
        for index, symbol in enumerate(symbols):
            address = symbol["st_value"]
            if (
                symbol["st_info"]["type"] != "STT_FUNC"
                or symbol["st_shndx"] == "SHN_UNDEF"
                or not address
                or symbol.name.startswith("_Z")
                or (versions and versions[index][1])
            ):
                continue
            key = address & ~1 if thumb else address
            found[key] = (*found.get(key, ()), symbol.name)
    except Exception:  # noqa: BLE001 - an unreadable table binds nothing
        return {}
    return found


@dataclass
class ExportBindings:
    """The other exported names of the functions one debug-info walk meets."""

    names: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    _built: dict[str, tuple[Function, str]] = field(default_factory=dict)
    _c_definitions: set[str] = field(default_factory=set)

    @classmethod
    def of(cls, library: Path) -> ExportBindings:
        try:
            with library.open("rb") as stream:
                elf = ELFFile(stream)  # type: ignore[no-untyped-call]
                return cls(default_export_names(elf))
        except Exception:  # noqa: BLE001 - an unreadable ELF binds nothing
            return cls()

    def note(
        self,
        die: Any,
        own: str,
        exports: Iterable[str],
        build: Callable[[str], Function],
    ) -> None:
        """Describe each other export of *die*'s code, by calling *build*."""
        low = die.attributes.get("DW_AT_low_pc")
        if low is None or own.startswith("_Z"):
            return
        for name in self.names.get(low.value, ()):
            if name != own and name in exports and name not in self._built:
                function = build(name)
                function.is_static = False  # the definition's linkage, not its own
                self._built[name] = function, own
                if attr_int(die.cu.get_top_DIE(), "DW_AT_language") in C_LANGUAGES:
                    self._c_definitions.add(own)

    def unnamed(self, described: Collection[str], slots: MemberSlots) -> list[Function]:
        """The functions noted for exports that no entry names itself. *slots*
        keeps the name of the definition: its signature is what they carry."""
        found = [
            (name, *built)
            for name, built in sorted(self._built.items())
            if name not in described
        ]
        slots.defined_as(
            (name, own, own in self._c_definitions) for name, _, own in found
        )
        return [function for _, function, _ in found]
