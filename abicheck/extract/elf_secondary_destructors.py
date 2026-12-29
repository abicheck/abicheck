# SPDX-License-Identifier: Apache-2.0
"""L0 destructor targets and method vcall words in secondary Itanium vtables.

The reader samples secondary groups with a published destructor thunk pair.
The comparison separately requires an actual D1/D0 slot anchor.
Relocations come from the live image; a verified sidecar supplies only names.
"""

from __future__ import annotations

import logging
from typing import Any

from elftools.elf.constants import SH_FLAGS
from elftools.elf.sections import SymbolTableSection

from ..model.covariant_vbase import covariant_receiver_lookup, covariant_vbase_lookup
from ..model.elf_facts import BENIGN_OSABI, ElfMetadata
from ..model.secondary_destructors import (
    MethodVcall,
    MethodVcalls,
    SlotPair,
    ThunkPairs,
    exported_destructor_pairs,
    exported_virtual_methods,
    virtual_lookup_offset,
)
from .elf_bulk_entries import symbols_of
from .elf_destructor_prefix import DestructorPrefix
from .elf_verified_vcall import read_verified_virtual_thunks, targets_complete_owner
from .elf_vtt_entries import _backed, _companion_sections, _slot_relocations
from .parse_failures import export_read_failed

_WORD = 8
log = logging.getLogger(__name__)

SecondaryFacts = tuple[
    dict[str, dict[str, SlotPair]],
    dict[str, dict[str, int]],
    MethodVcalls,
    MethodVcalls,
    dict[str, dict[str, int]],
    dict[str, dict[str, int]],
    dict[str, dict[str, str]],
]


def attach_secondary_vtables(
    elf: Any, meta: ElfMetadata, *, companion: Any = None
) -> None:
    facts = _read_secondary_vtables(elf, meta, companion=companion)
    if facts is not None:
        (
            meta.secondary_destructor_slots,
            meta.secondary_destructor_vcalls,
            meta.secondary_method_vcalls,
            meta.secondary_covariant_vcalls,
            verified_tops,
            verified_results,
            destructor_prefixes,
        ) = facts
        meta.secondary_verified_vcall_tops = verified_tops or None
        meta.secondary_verified_covariant_results = verified_results or None
        meta.secondary_destructor_prefixes = destructor_prefixes or None


def _read_secondary_vtables(
    elf: Any, meta: ElfMetadata, *, companion: Any = None
) -> SecondaryFacts | None:
    if elf["e_machine"] != "EM_X86_64" or elf.elfclass != 64 or not elf.little_endian:
        return None
    if export_read_failed():
        return None
    exports = {s.name for s in meta.symbols}
    pairs = exported_destructor_pairs(exports)
    methods = exported_virtual_methods(exports)
    exported_tables = {name for name in exports if name.startswith("_ZTV")}
    if not exported_tables:
        return {}, {}, {}, {}, {}, {}, {}
    try:
        return _read(elf, meta, exports, exported_tables, pairs, methods, companion)
    except Exception as exc:  # noqa: BLE001 - optional evidence
        log.debug("Secondary vtables not read: %s", exc)
        return None


def _read(
    elf: Any,
    meta: ElfMetadata,
    exports: set[str],
    exported_tables: set[str],
    pairs: dict[str, ThunkPairs],
    methods: dict[str, int],
    companion: Any,
) -> SecondaryFacts | None:
    tables = [
        section
        for section in elf.iter_sections()
        if isinstance(section, SymbolTableSection)
    ]
    dynsym = next(
        (section for section in tables if section["sh_type"] == "SHT_DYNSYM"), None
    )
    if dynsym is None:
        return None
    symbol_sources: list[
        tuple[SymbolTableSection, dict[int, tuple[int, int, int]] | None]
    ] = [(section, None) for section in tables if section is not dynsym]
    if companion is not None:
        separate = companion.get_section_by_name(".symtab")
        if isinstance(separate, SymbolTableSection):
            symbol_sources.append((separate, _companion_sections(elf, companion)))
    destructor_thunks = {
        thunk for rows in pairs.values() for pair in rows for thunk in pair
    }
    local_methods = _local_covariant_receivers(elf, exports, symbol_sources)
    verified_thunks, verified_wrappers = read_verified_virtual_thunks(
        elf,
        dynsym,
        meta,
        methods.keys() | destructor_thunks,
        {reference: size for reference, (_, size) in local_methods.items() if size > 0},
    )
    if not pairs and not methods and not local_methods:
        return {}, {}, {}, {}, {}, {}, {}
    spans: dict[str, tuple[int, int, int] | None] = {}
    wanted = exported_tables if methods or local_methods else pairs
    for sym in symbols_of(dynsym):
        if sym.name not in wanted or sym["st_info"]["type"] != "STT_OBJECT":
            continue
        index, size, start = sym["st_shndx"], int(sym["st_size"]), int(sym["st_value"])
        span = (index, start, size)
        if sym.name in spans:
            if spans[sym.name] != span:
                spans[sym.name] = None
        else:
            spans[sym.name] = (
                span
                if isinstance(index, int)
                and size >= 32
                and size % _WORD == 0
                and _backed(elf, index, (start, size))
                else None
            )
    slots = {
        start + offset
        for span in spans.values()
        if span is not None
        for _, start, size in (span,)
        for offset in range(0, size, _WORD)
    }
    if not slots:
        return {}, {}, {}, {}, {}, {}, {}
    relocs = _slot_relocations(elf, slots)
    if relocs is None:
        return None
    addresses = {r[1] for r in relocs.values() if r is not None and r[0] == "addr"}
    names: dict[int, set[str]] = {}
    _names_at(dynsym, addresses, names)
    for symtab_section, mapped in symbol_sources:
        _names_at(symtab_section, addresses, names, mapped)

    def referents(address: int) -> set[str]:
        target = relocs.get(address)
        if target is None:
            return set()
        if target[0] == "sym":
            return {target[1]} if target[2] == 0 else set()
        return names.get(target[1], set())

    result: dict[str, dict[str, SlotPair]] = {}
    vcalls: dict[str, dict[str, int]] = {}
    method_vcalls: MethodVcalls = {}
    covariant_vcalls: MethodVcalls = {}
    verified_tops: dict[str, dict[str, int]] = {}
    verified_results: dict[str, dict[str, int]] = {}
    destructor_prefixes: dict[str, dict[str, str]] = {}
    allow_prefixes = (
        not meta.has_textrel
        and not meta.is_pie
        and elf.header.e_type == "ET_DYN"
        and meta.osabi in BENIGN_OSABI
    )
    prefix_reader: DestructorPrefix | None = None
    for table, vtable_span in spans.items():
        if vtable_span is None:
            continue
        index, start, size = vtable_span
        section = elf.get_section(index)
        elf.stream.seek(int(section["sh_offset"]) + start - int(section["sh_addr"]))
        raw = elf.stream.read(size)
        if len(raw) != size:
            continue
        table_pairs = pairs.get(table, {})
        constraints = set(table_pairs.values())
        method_slots: dict[str, MethodVcall] = {}
        covariant_slots: dict[str, MethodVcall] = {}
        groups: dict[str, SlotPair] = {}
        ambiguous = set()
        for offset in range(0, len(raw) - 2 * _WORD, _WORD):
            at = start + offset
            if at in relocs:
                continue
            delta = -int.from_bytes(raw[offset : offset + _WORD], "little", signed=True)
            if not 0 < delta < 10**9:
                continue
            if "_ZTI" + table[4:] not in referents(at + _WORD):
                continue
            address_point = offset + 2 * _WORD
            if methods or local_methods:
                for slot in range(address_point, len(raw), _WORD):
                    # Scalar words delimit the contiguous relocated function slots.
                    if start + slot not in relocs:
                        break
                    targets = referents(start + slot)
                    if len(targets) != 1:
                        continue
                    thunk = next(iter(targets))
                    distance = methods.get(thunk)
                    relocation = relocs.get(start + slot)
                    if (
                        distance is None
                        and relocation is not None
                        and relocation[0] == "addr"
                    ):
                        local = local_methods.get((relocation[1], thunk))
                        if local is not None:
                            distance = local[0]
                    if distance is None or distance > address_point:
                        continue
                    method_word = address_point - distance
                    value = (
                        None
                        if start + method_word in relocs
                        else int.from_bytes(
                            raw[method_word : method_word + _WORD],
                            "little",
                            signed=True,
                        )
                    )
                    slots_by_kind = (
                        covariant_slots if thunk.startswith("_ZTc") else method_slots
                    )
                    slots_by_kind[str(slot)] = (thunk, address_point, value)
                    address = None
                    if (
                        relocation is not None
                        and relocation[0] == "addr"
                        and isinstance(relocation[1], int)
                    ):
                        address = relocation[1]
                    if (address, thunk) in verified_wrappers:
                        result_lookup = covariant_vbase_lookup(thunk)
                        if result_lookup is not None:
                            verified_results.setdefault(table, {})[str(slot)] = (
                                result_lookup[1]
                            )
                    if (address, thunk) in verified_thunks and targets_complete_owner(
                        thunk, table
                    ):
                        verified_tops.setdefault(table, {})[str(slot)] = -delta
            adjustment = str(delta)
            if address_point + _WORD >= len(raw) or (
                None not in constraints and adjustment not in constraints
            ):
                continue
            if adjustment in groups:
                ambiguous.add(adjustment)
                continue
            complete, deleting = referents(at + 2 * _WORD), referents(at + 3 * _WORD)
            groups[adjustment] = (
                offset + 2 * _WORD,
                next(iter(complete)) if len(complete) == 1 else None,
                next(iter(deleting)) if len(deleting) == 1 else None,
            )
        if method_slots:
            method_vcalls[table] = method_slots
        if covariant_slots:
            covariant_vcalls[table] = covariant_slots
        for adjustment in ambiguous:
            groups.pop(adjustment)
        if groups:
            result[table] = groups
        for adjustment, (address_point, complete_name, deleting_name) in groups.items():
            for slot, target in (
                (address_point, complete_name),
                (address_point + _WORD, deleting_name),
            ):
                if not allow_prefixes:
                    break
                lookup = None
                if target and target.endswith(("D1Ev", "D0Ev")):
                    lookup = virtual_lookup_offset(target[:-4] + "D1Ev", address_point)
                if (
                    target is not None
                    and (None, target) in verified_thunks
                    and targets_complete_owner(target, table)
                    and (
                        target.startswith("_ZTh")
                        or (
                            lookup is not None
                            and start + lookup not in relocs
                            and int.from_bytes(
                                raw[lookup : lookup + _WORD], "little", signed=True
                            )
                            == -int(adjustment)
                        )
                    )
                ):
                    destructor_prefixes.setdefault(table, {})[str(slot)] = "plain"
                    continue
                relocation = relocs.get(start + slot)
                if relocation is None or relocation[0] != "addr":
                    continue
                if prefix_reader is None:
                    prefix_reader = DestructorPrefix(elf, dynsym)
                prefix = prefix_reader.read(relocation[1])
                if prefix is not None:
                    getter, digit = prefix
                    destructor_prefixes.setdefault(table, {})[str(slot)] = (
                        f"{digit}:{getter}"
                    )
            if (
                complete_name is None
                or (complete_name, deleting_name) not in table_pairs
            ):
                continue
            word = virtual_lookup_offset(complete_name, address_point)
            if word is not None and start + word not in relocs:
                if (None, complete_name) in verified_thunks and targets_complete_owner(
                    complete_name, table
                ):
                    verified_tops.setdefault(table, {})[str(address_point)] = -int(
                        adjustment
                    )
                vcalls.setdefault(table, {})[str(word)] = int.from_bytes(
                    raw[word : word + _WORD], "little", signed=True
                )
    return (
        result,
        vcalls,
        method_vcalls,
        covariant_vcalls,
        verified_tops,
        verified_results,
        destructor_prefixes,
    )


def _local_covariant_receivers(
    elf: Any,
    exports: set[str],
    sources: list[tuple[SymbolTableSection, dict[int, tuple[int, int, int]] | None]],
) -> dict[tuple[int, str], tuple[int, int]]:
    """Names can come from a companion, but executable backing is always live."""
    methods = {}
    for table, mapped in sources:
        for sym in symbols_of(table):
            if not sym.name.startswith("_ZTc") or sym["st_info"]["bind"] != "STB_LOCAL":
                continue
            index = sym["st_shndx"]
            address = int(sym["st_value"])
            if (
                not isinstance(index, int)
                or index == 0
                or sym["st_info"]["type"] != "STT_FUNC"
            ):
                continue
            if mapped is not None:
                live = mapped.get(index)
                if live is None or not live[1] <= address < live[2]:
                    continue
                index = live[0]
            lookup = covariant_receiver_lookup(sym.name)
            if lookup is None or lookup[0] not in exports:
                continue
            section = elf.get_section(index)
            if (
                section is not None
                and section["sh_flags"] & SH_FLAGS.SHF_EXECINSTR
                and _backed(elf, index, (address, 1))
            ):
                size = int(sym["st_size"])
                backed_size = (
                    size if size > 0 and _backed(elf, index, (address, size)) else 0
                )
                methods[address, sym.name] = (lookup[1], backed_size)
    return methods


def _names_at(
    table: SymbolTableSection,
    addresses: set[int],
    names: dict[int, set[str]],
    mapped_sections: dict[int, tuple[int, int, int]] | None = None,
) -> None:
    for sym in symbols_of(table):
        address, index = int(sym["st_value"]), sym["st_shndx"]
        if not isinstance(index, int) or index == 0 or address not in addresses:
            continue
        if sym["st_info"]["type"] != "STT_FUNC" and not sym.name.startswith("_ZTI"):
            continue
        if mapped_sections is not None:
            mapped = mapped_sections.get(index)
            if mapped is None or not mapped[1] <= address < mapped[2]:
                continue
        if sym.name:
            names.setdefault(address, set()).add(sym.name)
