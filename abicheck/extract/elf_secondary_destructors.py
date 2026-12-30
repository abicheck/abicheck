# SPDX-License-Identifier: Apache-2.0
"""L0 destructor targets and method vcall words in secondary Itanium vtables.

The reader samples secondary groups with a published destructor thunk pair.
The comparison separately requires an actual D1/D0 slot anchor.
Relocations come from the live image; a verified sidecar supplies only names.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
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
from .elf_vtt_entries import _backed, _companion_sections, _Resolved, _slot_relocations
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
    spans = _vtable_spans(
        elf, dynsym, exported_tables if methods or local_methods else pairs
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

    verification = _Verification(
        methods, local_methods, verified_thunks, verified_wrappers
    )
    prefixes = (
        DestructorPrefix(elf, dynsym)
        if pairs
        and not meta.has_textrel
        and not meta.is_pie
        and elf.header.e_type == "ET_DYN"
        and meta.osabi in BENIGN_OSABI
        else None
    )
    collected: dict[str, _TableEvidence] = {}
    for name, span in spans.items():
        if span is None:
            continue
        index, start, size = span
        section = elf.get_section(index)
        elf.stream.seek(int(section["sh_offset"]) + start - int(section["sh_addr"]))
        raw = elf.stream.read(size)
        if len(raw) != size:
            continue
        table = _Vtable(name, start, raw, relocs, names)
        collected[name] = _scan_table(
            table, pairs.get(name, {}), verification, prefixes
        )
    return _assemble(collected)


def _assemble(tables: dict[str, _TableEvidence]) -> SecondaryFacts:
    return (
        {name: row.destructors for name, row in tables.items() if row.destructors},
        {name: row.vcalls for name, row in tables.items() if row.vcalls},
        {name: row.methods for name, row in tables.items() if row.methods},
        {name: row.covariant for name, row in tables.items() if row.covariant},
        {name: row.receiver_tops for name, row in tables.items() if row.receiver_tops},
        {
            name: row.result_offsets
            for name, row in tables.items()
            if row.result_offsets
        },
        {name: row.prefixes for name, row in tables.items() if row.prefixes},
    )


def _vtable_spans(
    elf: Any, dynsym: SymbolTableSection, wanted: Collection[str]
) -> dict[str, tuple[int, int, int] | None]:
    spans: dict[str, tuple[int, int, int] | None] = {}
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
    return spans


@dataclass(frozen=True)
class _Vtable:
    name: str
    start: int
    raw: bytes
    relocs: dict[int, _Resolved | None]
    names: dict[int, set[str]]

    def targets(self, offset: int) -> set[str]:
        target = self.relocs.get(self.start + offset)
        if target is None:
            return set()
        if target[0] == "sym":
            return {target[1]} if target[2] == 0 else set()
        return self.names.get(target[1], set())

    def word(self, offset: int) -> int | None:
        if self.start + offset in self.relocs:
            return None
        return int.from_bytes(self.raw[offset : offset + _WORD], "little", signed=True)

    def secondary_points(self) -> Iterator[tuple[int, int]]:
        for offset in range(0, len(self.raw) - 2 * _WORD, _WORD):
            top = self.word(offset)
            if (
                top is not None
                and -(10**9) < top < 0
                and "_ZTI" + self.name[4:] in self.targets(offset + _WORD)
            ):
                yield offset + 2 * _WORD, -top


@dataclass(frozen=True)
class _Verification:
    methods: dict[str, int]
    local: dict[tuple[int, str], tuple[int, int]]
    receiver: set[tuple[int | None, str]]
    result: set[tuple[int | None, str]]


@dataclass
class _TableEvidence:
    destructors: dict[str, SlotPair] = field(default_factory=dict)
    vcalls: dict[str, int] = field(default_factory=dict)
    methods: dict[str, MethodVcall] = field(default_factory=dict)
    covariant: dict[str, MethodVcall] = field(default_factory=dict)
    receiver_tops: dict[str, int] = field(default_factory=dict)
    result_offsets: dict[str, int] = field(default_factory=dict)
    prefixes: dict[str, str] = field(default_factory=dict)


def _method_slots(
    table: _Vtable,
    point: int,
    delta: int,
    proof: _Verification,
    output: _TableEvidence,
) -> None:
    for slot in range(point, len(table.raw), _WORD):
        # Scalar words delimit the contiguous relocated function slots.
        place = table.start + slot
        if place not in table.relocs:
            break
        targets = table.targets(slot)
        if len(targets) != 1:
            continue
        thunk = next(iter(targets))
        relocation = table.relocs.get(place)
        local_address = (
            relocation[1]
            if relocation is not None and relocation[0] == "addr"
            else None
        )
        distance = proof.methods.get(thunk)
        if distance is None and local_address is not None:
            local = proof.local.get((local_address, thunk))
            distance = local[0] if local is not None else None
        if distance is None or distance > point:
            continue
        slot_map = output.covariant if thunk.startswith("_ZTc") else output.methods
        slot_map[str(slot)] = (thunk, point, table.word(point - distance))
        if (local_address, thunk) in proof.result:
            result_lookup = covariant_vbase_lookup(thunk)
            if result_lookup is not None:
                output.result_offsets[str(slot)] = result_lookup[1]
        if (local_address, thunk) in proof.receiver and targets_complete_owner(
            thunk, table.name
        ):
            output.receiver_tops[str(slot)] = -delta


def _destructor_prefixes(
    table: _Vtable,
    group: SlotPair,
    adjustment: int,
    proof: _Verification,
    reader: DestructorPrefix,
    output: _TableEvidence,
) -> None:
    point, complete, deleting = group
    for slot, target in ((point, complete), (point + _WORD, deleting)):
        lookup = (
            virtual_lookup_offset(target[:-4] + "D1Ev", point)
            if target and target.endswith(("D1Ev", "D0Ev"))
            else None
        )
        if (
            target is not None
            and (None, target) in proof.receiver
            and targets_complete_owner(target, table.name)
            and (
                target.startswith("_ZTh")
                or (lookup is not None and table.word(lookup) == -adjustment)
            )
        ):
            output.prefixes[str(slot)] = "plain"
            continue
        relocation = table.relocs.get(table.start + slot)
        if (
            relocation is not None
            and relocation[0] == "addr"
            and (prefix := reader.read(relocation[1])) is not None
        ):
            getter, digit = prefix
            output.prefixes[str(slot)] = f"{digit}:{getter}"


def _single_target(table: _Vtable, slot: int) -> str | None:
    targets = table.targets(slot)
    return next(iter(targets)) if len(targets) == 1 else None


def _read_destructor_words(
    table: _Vtable,
    thunk_pairs: ThunkPairs,
    proof: _Verification,
    prefixes: DestructorPrefix | None,
    output: _TableEvidence,
) -> None:
    for delta_name, group in output.destructors.items():
        point, complete, deleting = group
        delta = int(delta_name)
        if prefixes is not None:
            _destructor_prefixes(table, group, delta, proof, prefixes, output)
        if complete is None or (complete, deleting) not in thunk_pairs:
            continue
        word = virtual_lookup_offset(complete, point)
        if word is None or (value := table.word(word)) is None:
            continue
        if (None, complete) in proof.receiver and targets_complete_owner(
            complete, table.name
        ):
            output.receiver_tops[str(point)] = -delta
        output.vcalls[str(word)] = value


def _scan_table(
    table: _Vtable,
    thunk_pairs: ThunkPairs,
    proof: _Verification,
    prefixes: DestructorPrefix | None,
) -> _TableEvidence:
    output = _TableEvidence()
    constraints = set(thunk_pairs.values())
    ambiguous: set[str] = set()
    for point, delta in table.secondary_points():
        if proof.methods or proof.local:
            _method_slots(table, point, delta, proof, output)
        adjustment = str(delta)
        if point + _WORD >= len(table.raw) or (
            None not in constraints and adjustment not in constraints
        ):
            continue
        if adjustment in output.destructors:
            ambiguous.add(adjustment)
            continue
        output.destructors[adjustment] = (
            point,
            _single_target(table, point),
            _single_target(table, point + _WORD),
        )
    for adjustment in ambiguous:
        output.destructors.pop(adjustment)
    _read_destructor_words(table, thunk_pairs, proof, prefixes, output)
    return output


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
