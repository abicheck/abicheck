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

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from ..model import Function
from .elf_bulk_entries import symbols_of
from .elf_symbol_versions import decode_versym

__all__ = ["ExportBindings"]


def _default_names(library: Path) -> dict[int, tuple[str, ...]]:
    """The C names a new link binds at each function address of *library*."""
    found: dict[int, tuple[str, ...]] = {}
    try:
        with library.open("rb") as stream:
            elf = ELFFile(stream)  # type: ignore[no-untyped-call]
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
    _built: dict[str, Function] = field(default_factory=dict)

    @classmethod
    def of(cls, library: Path) -> ExportBindings:
        return cls(_default_names(library))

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
                self._built[name] = build(name)

    def unnamed(self, described: Iterable[str]) -> list[Function]:
        """The functions noted for exports that no entry names itself."""
        known = frozenset(described)
        return [f for name, f in sorted(self._built.items()) if name not in known]
