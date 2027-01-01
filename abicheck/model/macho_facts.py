# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Mach-O export-trie and load-command facts as data.

The dataclasses ``abicheck.macho_metadata`` reads a Mach-O image into. Holds
no parsing logic (ADR-061 Phase 5)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from .elf_facts import SymbolBinding
from .execution_cache import memoized_property
from .export_read import ExportReadState
from .fact import Fact, bridge_legacy_and_fact


class MachoSymbolType(StrEnum):
    EXPORTED = "exported"  # N_EXT: externally visible
    WEAK = "weak"  # N_WEAK_DEF: weak definition
    REEXPORT = "reexport"  # re-exported from another dylib
    OTHER = "other"


@dataclass
class MachoExport:
    """A single exported symbol from a Mach-O binary."""

    name: str
    sym_type: MachoSymbolType = MachoSymbolType.EXPORTED
    is_weak: bool = False
    is_data: bool = False  # True when the symbol's section holds no code
    # Derived byte size of a ``_ZTV``/``_ZTI``/``_ZTT`` object: the distance to
    # the next defined symbol of its section (extract/macho_object_sizes.py),
    # the Mach-O stand-in for ELF ``st_size``. None = not derived (a
    # non-sized name, or a snapshot written before this field existed).
    size: int | None = None
    # The label that closes the derived span. The detector compares a size only
    # when both sides name the same closer: a different closer is a different
    # measurement (a stripped or moved label), not a changed object.
    size_bound_by: str | None = None


@dataclass
class MachoMetadata:
    """Mach-O metadata from a macOS dynamic library.

    NOTE: Do NOT add ``frozen=True`` — ``@memoized_property`` requires a
    writable ``__dict__``.
    """

    # Binary characteristics
    cpu_type: str = ""  # selected slice, e.g. "ARM64", "X86_64"
    cpu_types: list[str] = field(
        default_factory=list
    )  # ALL slices in a fat/universal binary
    filetype: str = ""  # e.g. "MH_DYLIB", "MH_BUNDLE"
    flags: int = 0  # MH_* flags bitmask

    # Install name (equivalent of ELF SONAME)
    install_name: str = ""  # LC_ID_DYLIB install name

    # Dependencies (equivalent of ELF DT_NEEDED)
    dependent_libs: list[str] = field(default_factory=list)  # LC_LOAD_DYLIB

    # Re-exported libraries
    reexported_libs: list[str] = field(default_factory=list)  # LC_REEXPORT_DYLIB

    # Weak-linked dependencies (LC_LOAD_WEAK_DYLIB): loaded when present, so a
    # missing one does not fail the load. Kept apart from ``dependent_libs`` so
    # a weak load never reads as a change to the hard dependency set. Tri-state:
    # None = not captured (legacy snapshot written before this field existed);
    # [] = parsed Mach-O carrying no weak load commands.
    weak_dependent_libs: list[str] | None = field(default=None, kw_only=True)

    # ADR-063 Phase 5: Fact[...] sibling of weak_dependent_libs -- the same
    # schema-version-driven case-(b) shape as rpaths_fact below.
    weak_dependent_libs_fact: Fact[list[str] | None] | None = field(
        default=None, kw_only=True
    )

    # Exported symbols
    exports: list[MachoExport] = field(default_factory=list)

    # Whether the size derivation (extract/macho_object_sizes) ran over this
    # image's symbol table. None = not recorded (a snapshot written before this
    # field existed); True = ran, so an export with no ``size`` has no closing
    # label. The layout detector refuses a Mach-O side that is not True: an
    # unrun derivation must read as not evaluated, never as zero findings.
    sizes_derived: bool | None = field(default=None, kw_only=True)

    # Imported (undefined, N_UNDF) external symbol names — the Mach-O analogue
    # of ELF undefined imports. Needed to see a CPython extension's libpython
    # C-API import surface (G14). Leading '_' stripped, matching exports.
    imported_symbols: list[str] = field(default_factory=list)

    # Version info from LC_ID_DYLIB
    current_version: str = ""  # e.g. "1.2.3"
    compat_version: str = ""  # e.g. "1.0.0"

    # Minimum OS version
    min_os_version: str = ""  # from LC_VERSION_MIN_MACOSX or LC_BUILD_VERSION

    # Runtime search paths (LC_RPATH) — the Mach-O analogue of ELF DT_RUNPATH.
    # Tri-state: None = not captured (legacy snapshot written before this
    # field existed); [] = parsed Mach-O carrying no LC_RPATH commands.
    rpaths: list[str] | None = None

    # ADR-063 Phase 5 (seventh batch): Fact[...] sibling of rpaths -- the
    # identical schema-version-driven case-(b) shape as ElfMetadata's/
    # PeMetadata's own case-(b) fields.
    rpaths_fact: Fact[list[str] | None] | None = field(default=None, kw_only=True)

    # ADR-079: how completely this block's export table was read --
    # model/export_read.py, persisted as the binary section's export_read
    # extension fact. ``UNRECORDED`` for a block no recording read produced
    # (and every document without the fact); never read as complete.
    # compare=False: a read outcome is provenance, not table content.
    export_read: ExportReadState = field(
        default=ExportReadState.UNRECORDED, compare=False, kw_only=True
    )

    # Public data names by equal section address. Singleton groups record
    # known addresses too. A name absent from every group is unobserved.
    data_export_groups: tuple[tuple[str, ...], ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    def __post_init__(self) -> None:
        self.rpaths, self.rpaths_fact = bridge_legacy_and_fact(
            self.rpaths, self.rpaths_fact, None, None
        )
        self.weak_dependent_libs, self.weak_dependent_libs_fact = (
            bridge_legacy_and_fact(
                self.weak_dependent_libs,
                self.weak_dependent_libs_fact,
                None,
                None,
            )
        )

    @memoized_property
    def measured_data_exports(self) -> frozenset[str]:
        """Names with a known address in regular storage."""
        return frozenset(
            name for group in self.data_export_groups or () for name in group
        )

    @memoized_property
    def export_map(self) -> dict[str, MachoExport]:
        """Name → MachoExport mapping (built once, cached on first access)."""
        return {e.name: e for e in self.exports if e.name}


def macho_export_linkage(
    exports: Iterable[MachoExport],
) -> dict[str, SymbolBinding | None]:
    """Each exported name's linkage, in the ELF vocabulary ``elf_binding`` uses.

    A Mach-O weak definition (``N_WEAK_DEF`` in the nlist, or the export
    trie's weak-definition flag) is coalesced the way an ELF ``WEAK`` symbol
    is, so it reads :attr:`SymbolBinding.WEAK`; any other export is a strong
    definition, :attr:`SymbolBinding.GLOBAL`. A name exported more than once
    with disagreeing linkage reads ``None``: unknown, never the last entry's
    value (the same fail-closed rule the ELF alias path applies).
    """
    linkage: dict[str, SymbolBinding | None] = {}
    for export in exports:
        if not export.name:
            continue
        value = SymbolBinding.WEAK if export.is_weak else SymbolBinding.GLOBAL
        previous = linkage.get(export.name, value)
        linkage[export.name] = value if previous is value else None
    return linkage
