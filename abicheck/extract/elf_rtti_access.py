# SPDX-License-Identifier: Apache-2.0
"""Direct-base access, offsets and vbase words in x86-64 Itanium RTTI."""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

from elftools.elf.constants import SH_FLAGS
from elftools.elf.sections import SymbolTableSection

from ..model.covariant_vbase import VbaseWord, VbaseWords
from .elf_bulk_entries import relocations_of, symbol_at, symbols_of
from .elf_verified_vcall import is_simple_owned_method
from .elf_vtt_entries import _backed, _companion_sections
from .parse_failures import export_read_failed

if TYPE_CHECKING:
    from ..model.elf_facts import ElfMetadata

log = logging.getLogger(__name__)
_CLASS = "_ZTVN10__cxxabiv117__class_type_infoE"
_SI = "_ZTVN10__cxxabiv120__si_class_type_infoE"
_VMI = "_ZTVN10__cxxabiv121__vmi_class_type_infoE"

#: Descriptor -> direct base -> whether it is public.
Access = dict[str, dict[str, bool]]
#: Descriptor -> direct base -> its offset in bytes. A virtual base has none.
Offsets = dict[str, dict[str, int]]
Reference = tuple[Literal["symbol", "address"], int, int]


@dataclass(frozen=True, slots=True)
class _Descriptor:
    name: str
    section: int
    start: int
    size: int
    index: int | None = None


def attach_rtti_layout(elf: Any, meta: ElfMetadata, *, companion: Any = None) -> None:
    if (
        elf["e_machine"] != "EM_X86_64"
        or elf.elfclass != 64
        or not elf.little_endian
        or export_read_failed()
    ):
        return
    if companion is not None and meta.rtti_virtual_base_words is None:
        return
    try:
        found = _edges(elf, companion)
    except Exception as exc:  # noqa: BLE001 - optional malformed metadata is unknown
        log.debug("RTTI access flags unavailable: %s", exc)
        return
    if found is not None:
        access, offsets, words, local_sizes, secondary_offsets = found
        if companion is None:
            meta.rtti_access = access
            meta.rtti_base_offsets = offsets
            meta.rtti_virtual_base_words = words
            meta.rtti_local_vtable_sizes = local_sizes or None
            meta.rtti_verified_virtual_base_offsets = secondary_offsets or None
        else:
            meta.rtti_virtual_base_words = (meta.rtti_virtual_base_words or {}) | words
            if secondary_offsets:
                meta.rtti_verified_virtual_base_offsets = (
                    meta.rtti_verified_virtual_base_offsets or {}
                ) | secondary_offsets
            if local_sizes:
                meta.rtti_local_vtable_sizes = (
                    meta.rtti_local_vtable_sizes or {}
                ) | local_sizes


def _local_objects(
    elf: Any,
    companion: Any,
    dynamic_names: set[str],
    dynamic_addresses: set[int],
) -> list[_Descriptor]:
    sources: list[
        tuple[SymbolTableSection, dict[int, tuple[int, int, int]] | None]
    ] = []
    live = elf.get_section_by_name(".symtab")
    if isinstance(live, SymbolTableSection):
        sources.append((live, None))
    if companion is not None:
        separate = companion.get_section_by_name(".symtab")
        if isinstance(separate, SymbolTableSection):
            sources.append((separate, _companion_sections(elf, companion)))

    by_name: dict[str, set[_Descriptor]] = {}
    by_address: dict[int, set[str]] = {}
    for table, mapped in sources:
        for sym in symbols_of(table):
            if (
                not sym.name.startswith(("_ZTI", "_ZTV"))
                or sym["st_info"]["type"] != "STT_OBJECT"
            ):
                continue
            index, start, size = (
                sym["st_shndx"],
                int(sym["st_value"]),
                int(sym["st_size"]),
            )
            if not isinstance(index, int) or index == 0 or size <= 0:
                continue
            if mapped is not None:
                match = mapped.get(index)
                if match is None or not match[1] <= start < start + size <= match[2]:
                    continue
                index = match[0]
            by_address.setdefault(start, set()).add(sym.name)
            if sym.name not in dynamic_names and sym["st_info"]["bind"] == "STB_LOCAL":
                by_name.setdefault(sym.name, set()).add(
                    _Descriptor(sym.name, index, start, size)
                )
    return [
        row
        for names in by_name.values()
        if len(names) == 1
        for row in names
        if row.start not in dynamic_addresses
        and len(by_address[row.start]) == 1
        and _backed(elf, row.section, (row.start, row.size))
        and elf.get_section(row.section)["sh_flags"] & SH_FLAGS.SHF_ALLOC
    ]


def _reference_at(
    refs: dict[int, Reference | None],
    packed_slots: set[int],
    start: int,
    raw: bytes,
    offset: int,
) -> Reference | None:
    address = start + offset
    if address in packed_slots:
        return "address", struct.unpack_from("<Q", raw, offset)[0], 0
    return refs.get(address)


def _loaded_bytes(elf: Any, address: int, size: int) -> bytes:
    offsets = list(elf.address_offsets(address, size))
    if len(offsets) != 1:
        return b""
    elf.stream.seek(offsets[0])
    data: bytes = elf.stream.read(size)
    return data


def _base_slots(
    kind: str,
    raw: bytes,
    start: int,
    refs: dict[int, Reference | None],
    packed_slots: set[int],
) -> range | None:
    if kind == _CLASS:
        return range(0) if len(raw) == 16 else None
    if kind == _SI:
        return range(16, 24, 8) if len(raw) == 24 else None
    if (
        kind != _VMI
        or len(raw) < 40
        or any(
            addr in refs or addr in packed_slots for addr in (start + 16, start + 20)
        )
    ):
        return None
    count = struct.unpack_from("<I", raw, 20)[0]
    return range(24, len(raw), 16) if len(raw) == 24 + count * 16 else None


def _base_reference(
    raw: bytes,
    kind: str,
    start: int,
    slot: int,
    refs: dict[int, Reference | None],
    packed_slots: set[int],
) -> Reference | None:
    flags = start + slot + 8
    if kind == _VMI and (flags in refs or flags in packed_slots):
        return None
    target = _reference_at(refs, packed_slots, start, raw, slot)
    return target if target is not None and target[2] == 0 else None


def _known_base_name(
    syms: SymbolTableSection,
    target: Reference,
    by_address: dict[int, int | None],
) -> str | None:
    index = target[1] if target[0] == "symbol" else by_address.get(target[1])
    return symbol_at(syms, index).name if index is not None else None


def _matches_typeinfo_name(
    elf: Any, syms: SymbolTableSection, encoded: str, target: Reference | None
) -> bool:
    if target is None or target[2]:
        return False
    expected = encoded.encode("utf-8") + b"\0"
    address = target[1]
    if target[0] == "symbol":
        name = symbol_at(syms, address)
        if (
            name.name != "_ZTS" + encoded
            or name["st_info"]["type"] != "STT_OBJECT"
            or not isinstance(name["st_shndx"], int)
            or name["st_size"] != len(expected)
        ):
            return False
        address = int(name["st_value"])
    return _loaded_bytes(elf, address, len(expected)) == expected


def _local_rtti_matches(
    elf: Any,
    syms: SymbolTableSection,
    descriptor: _Descriptor,
    refs: dict[int, Reference | None],
    packed_slots: set[int],
    by_address: dict[int, int | None],
    local_bases: dict[int, _Descriptor],
) -> bool:
    """Identify a local class descriptor without inferring its ancestors' layout."""
    head = refs.get(descriptor.start)
    if head is None or head[0] != "symbol" or head[2] != 16:
        return False
    kind = symbol_at(syms, head[1]).name
    if kind not in (_CLASS, _SI, _VMI):
        return False
    raw = _loaded_bytes(elf, descriptor.start, descriptor.size)
    if len(raw) != descriptor.size:
        return False
    slots = _base_slots(kind, raw, descriptor.start, refs, packed_slots)
    if slots is None:
        return False
    for slot in slots:
        base = _base_reference(raw, kind, descriptor.start, slot, refs, packed_slots)
        if base is None:
            return False
        name = _known_base_name(syms, base, by_address)
        if name is None and base[0] == "address" and base[1] in local_bases:
            name = local_bases[base[1]].name
        if not name or not name.startswith("_ZTI") or name == descriptor.name:
            return False
    name_reference = _reference_at(refs, packed_slots, descriptor.start, raw, 8)
    return _matches_typeinfo_name(elf, syms, descriptor.name[4:], name_reference)


def _edges(
    elf: Any, companion: Any
) -> tuple[Access, Offsets, VbaseWords, dict[str, int], Offsets] | None:
    syms = elf.get_section_by_name(".dynsym")
    rels = elf.get_section_by_name(".rela.dyn")
    if (
        syms is None
        or rels is None
        or elf.get_section(rels["sh_link"]).name != ".dynsym"
    ):
        return None
    # Restrict the initial table scan to files that actually reference base-bearing RTTI.
    if not any(sym.name in (_VMI, _SI) for sym in symbols_of(syms)):
        return {}, {}, {}, {}, {}
    by_address: dict[int, int | None] = {}
    dynamic_addresses: set[int] = set()
    dynamic_names: set[str] = set()
    methods_by_address: dict[int, str | None] = {}
    vtables: dict[str, _Descriptor | None] = {}
    descriptors: list[_Descriptor] = []
    for symbol_index, sym in enumerate(symbols_of(syms)):
        index = sym["st_shndx"]
        if not isinstance(index, int):
            continue
        start, size = int(sym["st_value"]), int(sym["st_size"])
        dynamic_names.add(sym.name)
        if size > 0:
            dynamic_addresses.add(start)
        is_object = sym["st_info"]["type"] == "STT_OBJECT"
        if (
            sym["st_info"]["type"] == "STT_FUNC"
            and size > 0
            and sym.name.startswith("_ZN")
        ):
            methods_by_address[start] = (
                sym.name if start not in methods_by_address else None
            )
        if sym.name.startswith("_ZTV"):
            vtables[sym.name] = (
                _Descriptor(sym.name, index, start, size)
                if is_object and sym.name not in vtables
                else None
            )
        if sym.name.startswith("_ZTI") and is_object:
            descriptors.append(_Descriptor(sym.name, index, start, size, symbol_index))
            if size > 0:
                by_address[start] = symbol_index if start not in by_address else None
    local = _local_objects(elf, companion, dynamic_names, dynamic_addresses)
    if companion is not None and not local:
        return None
    local_bases = {row.start: row for row in local if row.name.startswith("_ZTI")}
    local_tables = {row.name: row for row in local if row.name.startswith("_ZTV")}
    descriptors.extend(
        row
        for row in local_bases.values()
        if vtables.get("_ZTV" + row.name[4:]) is not None
        or "_ZTV" + row.name[4:] in local_tables
    )
    refs: dict[int, Reference | None] = {}
    for rel in relocations_of(rels):
        addr = rel["r_offset"]
        target: Reference | None = None
        if addr not in refs:
            if rel["r_info_type"] == 1:
                target = ("symbol", rel["r_info_sym"], rel["r_addend"])
            elif rel["r_info_type"] == 8 and rel["r_info_sym"] == 0:
                target = ("address", rel["r_addend"], 0)
        refs[addr] = target
    # RELR stores the addend in the relocated word itself.
    packed_slots: set[int] = set()
    for section in elf.iter_sections(type="SHT_RELR"):
        for rel in relocations_of(section):
            address = rel["r_offset"]
            if address in refs or address in packed_slots:
                return None
            packed_slots.add(address)
    result: Access = {}
    placed: Offsets = {}
    vbase_words: VbaseWords = {}
    local_sizes: dict[str, int] = {}
    secondary_offsets: Offsets = {}
    seen = set()
    for descriptor in descriptors:
        name, start, size = descriptor.name, descriptor.start, descriptor.size
        if name in seen:
            result.pop(name, None)
            placed.pop(name, None)
            vbase_words.pop(name, None)
            secondary_offsets.pop(name, None)
            local_sizes.pop("_ZTV" + name[4:], None)
            continue
        seen.add(name)
        head = refs.get(start)
        if head is None or head[0] != "symbol" or head[2] != 16:
            continue
        kind = symbol_at(syms, head[1]).name
        if kind not in (_SI, _VMI):
            continue
        section = elf.get_section(descriptor.section)
        offset = start - section["sh_addr"]
        if (
            section["sh_type"] != "SHT_PROGBITS"
            or offset < 0
            or size < (24 if kind == _SI else 40)
            or offset + size > section["sh_size"]
        ):
            continue
        elf.stream.seek(section["sh_offset"] + offset)
        raw = elf.stream.read(size)
        if len(raw) != size:
            continue
        slots = _base_slots(kind, raw, start, refs, packed_slots)
        if slots is None:
            continue
        edges: dict[str, bool] = {}
        offsets: dict[str, int] = {}
        lookups: dict[str, int] = {}
        has_local_base = False
        for slot in slots:
            target = _base_reference(raw, kind, start, slot, refs, packed_slots)
            if target is None:
                break
            base = _known_base_name(syms, target, by_address)
            # SI implies one public nonvirtual base at offset zero.
            flags = 2 if kind == _SI else struct.unpack_from("<q", raw, slot + 8)[0]
            if (
                base is None
                and target[0] == "address"
                and flags & 1
                and target[1] in local_bases
            ):
                local_base = local_bases[target[1]]
                base = local_base.name
                if vtables.get("_ZTV" + base[4:]) is None and not _local_rtti_matches(
                    elf, syms, local_base, refs, packed_slots, by_address, local_bases
                ):
                    break
                has_local_base = True
            if not base or not base.startswith("_ZTI") or base in edges:
                break
            edges[base] = bool(flags & 2)
            if flags & 1:
                distance = -(flags >> 8)
                if distance >= 24 and distance % 8 == 0:
                    lookups[base] = distance
            else:
                offsets[base] = flags >> 8
        else:
            # Local RTTI can anchor a vbase word without adding exported RTTI
            # access or nonvirtual layout facts to the public comparison.
            table_name = "_ZTV" + name[4:]
            local_table = local_tables.get(table_name)
            if descriptor.index is not None:
                if not has_local_base:
                    result[name] = edges
                    placed[name] = offsets
                if by_address.get(start) != descriptor.index:
                    continue
                if companion is not None and not has_local_base and local_table is None:
                    continue
            table = local_table or vtables.get(table_name)
            if lookups and table is not None:
                try:
                    words, verified = _virtual_words(
                        elf,
                        table,
                        descriptor,
                        lookups,
                        refs,
                        packed_slots,
                        syms,
                        methods_by_address,
                    )
                except Exception:  # noqa: BLE001 - preserve the independently read RTTI edges
                    log.debug("Could not read vbase words for %s", name)
                else:
                    if words:
                        vbase_words[name] = words
                        if verified:
                            secondary_offsets[name] = verified
                        if local_table is not None:
                            local_sizes[table_name] = local_table.size
    return result, placed, vbase_words, local_sizes, secondary_offsets


def _defined_method_name(
    slot: Reference | None, syms: Any, methods_by_address: dict[int, str | None]
) -> str | None:
    if slot is None or slot[2] != 0:
        return None
    mode, method_ref, _ = slot
    if mode == "symbol":
        if not 0 < method_ref < syms.num_symbols():
            return None
        declaration = symbol_at(syms, method_ref)
        if (
            declaration["st_info"]["type"] != "STT_FUNC"
            or not isinstance(declaration["st_shndx"], int)
            or declaration["st_shndx"] == 0
        ):
            return None
        return cast("str", declaration.name)
    return methods_by_address.get(method_ref)


def _virtual_words(
    elf: Any,
    table: _Descriptor,
    descriptor: _Descriptor,
    lookups: dict[str, int],
    refs: dict[int, Reference | None],
    packed_slots: set[int],
    syms: Any,
    methods_by_address: dict[int, str | None],
) -> tuple[dict[str, VbaseWord], dict[str, int]]:
    base, size = table.start, table.size
    section = elf.get_section(table.section)
    offset = base - section["sh_addr"]
    if (
        section["sh_type"] != "SHT_PROGBITS"
        or offset < 0
        or size < 32
        or size % 8
        or offset + size > section["sh_size"]
    ):
        return {}, {}
    raw = _loaded_bytes(elf, base, size)
    if len(raw) != size:
        return {}, {}
    address_point = None
    secondary: dict[str, set[int]] = {}
    for at in range(8, size - 8, 8):
        if base + at - 8 in refs or base + at - 8 in packed_slots:
            continue
        target = _reference_at(refs, packed_slots, base, raw, at)
        if target != ("address", descriptor.start, 0) and (
            descriptor.index is None or target != ("symbol", descriptor.index, 0)
        ):
            continue
        top = struct.unpack_from("<q", raw, at - 8)[0]
        if top == 0:
            if address_point is not None:
                return {}, {}
            address_point = at + 8
        elif -(10**9) < top < 0:
            first_slot = _reference_at(refs, packed_slots, base, raw, at + 8)
            method = _defined_method_name(first_slot, syms, methods_by_address)
            if method:
                secondary.setdefault(method, set()).add(-top)
    if address_point is None:
        return {}, {}
    words = {
        base_type: (
            distance,
            address_point - distance,
            None
            if base + address_point - distance in refs
            or base + address_point - distance in packed_slots
            else struct.unpack_from("<q", raw, address_point - distance)[0],
        )
        for base_type, distance in lookups.items()
        if distance <= address_point
    }
    expected = {}
    for base_type in words:
        offsets = {
            offset
            for name, positions in secondary.items()
            if is_simple_owned_method(name, base_type[4:])
            for offset in positions
        }
        if len(offsets) == 1:
            expected[base_type] = offsets.pop()
    return words, expected
