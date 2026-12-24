# SPDX-License-Identifier: Apache-2.0
"""Collect public ELF exports and imports from a buffered symbol table."""

from __future__ import annotations

from collections import Counter

from elftools.elf.sections import SymbolTableSection

from ..model.elf_facts import (
    ElfImport,
    ElfMetadata,
    ElfSymbol,
    SymbolBinding,
    SymbolType,
)
from ..model.name_decoration.elf_version import ElfVersioned, encode
from .elf_bulk_entries import symbols_of
from .elf_code_hash import CodeHasher
from .elf_symbol_origin import guess_symbol_origin
from .elf_symbol_tables import _BINDING_MAP, _HIDDEN_VISIBILITIES, _TYPE_MAP
from .parse_failures import note_export_read_failure

# Alignment derived from a symbol address is only meaningful up to the page
# size — PT_LOAD segments map page-aligned, so intra-page alignment survives
# relocation while anything larger is a load-address accident.
_PAGE_ALIGNMENT_CAP = 4096


def _value_alignment(st_value: int) -> int:
    """Power-of-two alignment of *st_value*, capped at the page size.

    0 means unknown (st_value of 0 carries no alignment information).
    """
    if st_value <= 0:
        return 0
    return min(st_value & -st_value, _PAGE_ALIGNMENT_CAP)


def parse_dynsym_entries(
    section: SymbolTableSection,
    meta: ElfMetadata,
    hasher: CodeHasher,
    *,
    dynamic: bool = False,
) -> None:
    """The symbol walk itself, with the string table already buffered.

    Split from :func:`_parse_dynsym` only so the buffering wraps the whole
    walk in one ``with`` block; the classification logic is unchanged.
    """
    observe_storage = (
        dynamic
        and meta.machine == "EM_X86_64"
        and meta.elf_class == 64
        and meta.ei_data == "LSB"
        and meta.osabi in {"ELFOSABI_SYSV", "ELFOSABI_GNU", "ELFOSABI_LINUX"}
    )
    storage: dict[tuple[SymbolType, int, int], list[int]] = {}
    for sym in symbols_of(section):
        binding_str = sym.entry.st_info.bind
        type_str = sym.entry.st_info.type
        vis_str = sym.entry.st_other.visibility
        binding = _BINDING_MAP.get(binding_str, SymbolBinding.OTHER)
        name = sym.name

        # Any STT_TLS entry (defined or undefined import) means the library
        # participates in TLS — used to gate the DF_STATIC_TLS finding so a
        # TLS-free library is never flagged (G23-A1).
        if type_str == "STT_TLS":
            meta.has_tls_symbols = True

        # Collect undefined symbols as imports.
        if sym.entry.st_shndx == "SHN_UNDEF":
            if not name or binding == SymbolBinding.LOCAL:
                continue
            sym_type = _TYPE_MAP.get(type_str, SymbolType.NOTYPE)
            meta.imports.append(
                ElfImport(
                    name=name,
                    binding=binding,
                    sym_type=sym_type,
                    version="",  # correlated later via .gnu.version
                    is_default=True,
                )
            )
            continue

        # Skip absolute (version-def markers).
        if sym.entry.st_shndx == "SHN_ABS":
            continue

        # Skip local symbols — not part of public ABI surface
        if binding == SymbolBinding.LOCAL:
            continue

        # Skip hidden/internal — not exported from DSO
        if vis_str in _HIDDEN_VISIBILITIES:
            continue

        sym_type = _TYPE_MAP.get(type_str, SymbolType.OTHER)
        if sym.entry.st_shndx == "SHN_COMMON" and sym_type is SymbolType.OBJECT:
            # gold marks an unallocated common symbol by its section alone.
            sym_type = SymbolType.COMMON
        if not name:
            # A defined, global, visible entry with no name is a corrupt
            # .dynsym entry (its st_name points outside .dynstr), not an export.
            note_export_read_failure(
                "malformed .dynsym entry: exported symbol has no name"
            )

        # NOTE: pyelftools does NOT embed version suffixes (@@/@ notation) in
        # sym.name — that's a readelf text-output artifact. Symbol version info
        # comes from the .gnu.version section correlated with .gnu.version_d/r,
        # which is parsed separately in _parse_version_def/_parse_version_need.
        # We leave version="" here; callers correlate via versions_defined/required.

        value = int(sym.entry.st_value)
        shndx = sym.entry.st_shndx
        if (
            observe_storage
            and sym_type in {SymbolType.OBJECT, SymbolType.TLS}
            and binding in {SymbolBinding.GLOBAL, SymbolBinding.WEAK}
            and isinstance(shndx, int)
            and sym.entry.st_size > 0
            and name
        ):
            storage.setdefault((sym_type, shndx, value), []).append(len(meta.symbols))
        meta.symbols.append(
            ElfSymbol(
                name=name,
                binding=binding,
                sym_type=sym_type,
                size=sym.entry.st_size,
                version="",
                is_default=True,
                visibility=vis_str.replace("STV_", "").lower(),
                origin_lib=guess_symbol_origin(name, meta.needed) if dynamic else None,
                value_alignment=_value_alignment(value),
                code_hash=(
                    hasher.hash(value, sym.entry.st_size, shndx)
                    if type_str == "STT_FUNC"
                    else ""
                ),
            )
        )
    if observe_storage:
        meta._object_alias_ordinals = tuple(
            tuple(group) for group in storage.values() if len(group) > 1
        )


def finalize_object_aliases(meta: ElfMetadata) -> None:
    ordinals = meta._object_alias_ordinals
    if ordinals is None:
        return
    meta._object_alias_ordinals = None
    if not ordinals:
        meta.object_alias_groups = ()
        meta.weak_object_alias_groups = ()
        meta.versioned_object_alias_groups = ()
        meta.tls_alias_groups = ()
        return
    aliases = meta.symbol_aliases
    names = [
        encode(ElfVersioned(symbol.name, symbol.version or None))
        for symbol in meta.symbols
    ]
    counts = Counter(names)
    strong_groups = []
    weak_groups = []
    versioned_groups = []
    tls_groups = []
    for group in ordinals:
        if meta.symbols[group[0]].sym_type is SymbolType.TLS:
            tls_names = tuple(
                names[index] for index in group if counts[names[index]] == 1
            )
            if len(tls_names) > 1:
                tls_groups.append(tuple(sorted(tls_names)))
            continue
        unversioned = [
            symbol
            for index in group
            if not (symbol := meta.symbols[index]).version
            and len(aliases[symbol.name]) == 1
        ]
        strong = tuple(
            symbol.name
            for symbol in unversioned
            if symbol.binding is SymbolBinding.GLOBAL
        )
        if len(strong) > 1:
            strong_groups.append(tuple(sorted(strong)))
        if len(unversioned) > len(strong) and len(unversioned) > 1:
            weak_groups.append(tuple(sorted(symbol.name for symbol in unversioned)))
        versioned = tuple(names[index] for index in group if counts[names[index]] == 1)
        if len(versioned) > 1 and any(meta.symbols[index].version for index in group):
            versioned_groups.append(tuple(sorted(versioned)))
    meta.object_alias_groups = tuple(sorted(strong_groups))
    meta.weak_object_alias_groups = tuple(sorted(weak_groups))
    meta.versioned_object_alias_groups = tuple(sorted(versioned_groups))
    meta.tls_alias_groups = tuple(sorted(tls_groups))
