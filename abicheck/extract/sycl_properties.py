# SPDX-License-Identifier: Apache-2.0
"""Read the DPC++ device-image property sets from a host ELF.

The DPC++ offload wrapper describes each embedded device image with property
sets (``sycl/source/detail/compiler.hpp``) placed in host data. The runtime reads
them before a launch: ``SYCL/device requirements`` lists the aspects and
fixed work-group / sub-group sizes the image's kernels need. The offload
entry table includes kernels without parameter optimization records. An
excluded device or launch size causes the launch to fail.

The structures hold pointers, so in a shared object every pointer field is a
relative relocation; the reader finds a property set as three consecutive
relocated words whose first points at a ``SYCL/`` name. Only x86-64 ELF64 is
read (``R_X86_64_RELATIVE`` or its packed RELR form).
"""

from __future__ import annotations

import struct
from collections import Counter
from collections.abc import Callable, Set
from dataclasses import dataclass, field
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection, RelrRelocationSection

from ..model.elf_facts import SyclSpecMemberDefault
from .elf_bulk_entries import relocations_of
from .sycl_argument_masks import decode_argument_mask, place_arguments
from .sycl_aspect_provenance import image_aspect_layout
from .sycl_cuda_arguments import CUDA_TARGET, is_cuda_fatbinary, read_cuda_arguments
from .sycl_image_payload import MAX_IMAGE_BYTES, ZSTD_MAGIC, decompress_sycl_payload
from .sycl_opencl_cpu_arguments import is_opencl_cpu_header, read_opencl_cpu_arguments
from .sycl_spirv_arguments import read_kernel_arguments
from .sycl_spirv_execution_modes import read_spirv_execution_modes
from .sycl_spirv_linkage import read_kernel_linkage
from .sycl_spirv_specialization import read_specialization_uses
from .sycl_zebin_arguments import is_zebin_header, read_zebin_arguments

__all__ = ["read_sycl_kernel_requirements"]

_R_X86_64_RELATIVE = 8
_SET_SIZE = 24  # name, begin, end
_PROP_SIZE = 32  # name, value, type (u32 + pad), size (u64)
_TYPE_UINT32, _TYPE_BYTES, _TYPE_STRING = 1, 2, 3
_REQUIREMENTS = "SYCL/device requirements"
_KERNELS = "SYCL/kernel param opt"
_KERNEL_NAMES = "SYCL/kernel names"
_GLOBALS = "SYCL/device globals"
_SPEC = "SYCL/specialization constants"
_SPEC_DEFAULTS = "SYCL/specialization constants default values"
_EXPORTED = "SYCL/exported symbols"
_IMPORTED = "SYCL/imported symbols"
_NO_ID = 0xFFFFFFFF  # a padding element of a composite constant
_NAME_LIMIT = 64 * 1024
_NAME_CHUNK_SIZE = 256
_WG = "reqd_work_group_size"
_WG_WIDE = "reqd_work_group_size_uint64_t"
_WG_DIM = "work_group_num_dim"
# Requirement name -> element width of its byte-array value.
_SIZED = {
    "aspects": 4,
    _WG: 4,
    _WG_WIDE: 8,
}
_SCALAR = ("reqd_sub_group_size", _WG_DIM)
# DPC++ ELF64 layouts. Version 2 carries two manifest pointers before
# the binary range. Version 3 removed them.
_IMAGE_LAYOUTS = ((64, b"\x03\x00\x04"), (80, b"\x02\x00\x04"))
_NEW_ENTRY_HEADER = struct.pack("<QHHI", 0, 1, 8, 0)
_SPIRV_MAGICS = (b"\x03\x02\x23\x07", b"\x07\x23\x02\x03")
_OPENCL_CPU_TARGET = "spir64_x86_64"


class _Image:
    def __init__(self, elf: ELFFile) -> None:
        self.elf = elf
        self.loads = [seg for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"]
        self.rel: dict[int, int] = {}
        for section in elf.iter_sections():
            if isinstance(section, RelocationSection) and section.is_RELA():
                for reloc in relocations_of(section):
                    if reloc["r_info_type"] == _R_X86_64_RELATIVE:
                        self.rel[reloc["r_offset"]] = reloc["r_addend"]
            elif isinstance(section, RelrRelocationSection):
                for reloc in relocations_of(section):
                    address = reloc["r_offset"]
                    if (word := self.read(address, 8)) is not None:
                        self.rel[address] = int.from_bytes(word, "little")

    def read(self, address: int, size: int) -> bytes | None:
        for seg in self.loads:
            start = seg["p_vaddr"]
            if start <= address and address + size <= start + seg["p_filesz"]:
                self.elf.stream.seek(seg["p_offset"] + address - start)
                data = self.elf.stream.read(size)
                return data if len(data) == size else None
        return None

    def cstr(self, address: int, limit: int = _NAME_LIMIT) -> str | None:
        out = bytearray()
        while len(out) < limit:
            size = min(_NAME_CHUNK_SIZE, limit - len(out))
            data = self.read(address, size)
            # The terminator can be in the last few bytes of a load segment.
            while data is None and size > 1:
                size //= 2
                data = self.read(address, size)
            if not data:
                return None
            prefix, separator, _ = data.partition(b"\0")
            out.extend(prefix)
            if separator:
                return (
                    out.decode("ascii")
                    if out and all(32 <= c <= 126 for c in out)
                    else None
                )
            address += len(data)
        return None

    def pointer(self, slot: int) -> int | None:
        return self.rel.get(slot)


def _value(image: _Image, name: str, kind: int, value: int | None, size: int) -> Any:
    if kind == _TYPE_UINT32:
        return [size]  # the value is stored in the size field
    if kind != _TYPE_BYTES or value is None or size < 8:
        return None
    data = image.read(value, size)
    if data is None:
        return None
    width = _SIZED.get(name, 0)
    body = data[8:]  # a bit-size header precedes the bytes
    if not width or len(body) % width:
        return None
    code = "<I" if width == 4 else "<Q"
    return [struct.unpack_from(code, body, i)[0] for i in range(0, len(body), width)]


def _device_global_size(
    image: _Image, kind: int, value: int | None, size: int
) -> int | None:
    """Read the size preceding device_image_scope in the property value."""
    if kind != _TYPE_BYTES or value is None or size < 12:
        return None
    data = image.read(value, size)
    if data is None:
        return None
    return int(struct.unpack_from("<I", data, 8)[0])


@dataclass(frozen=True)
class _SpecializationLayout:
    members: tuple[tuple[int, int, int], ...]
    size: int
    ids: frozenset[int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "ids", frozenset(spec_id for spec_id, _, _ in self.members)
        )

    @property
    def first_id(self) -> int:
        return min(self.ids)


def _specialization_layout(
    image: _Image, kind: int, value: int | None, size: int
) -> _SpecializationLayout | None:
    """Read the scalar leaf descriptors of a DPC++ specialization constant."""
    data = image.read(value, size) if kind == _TYPE_BYTES and value else None
    if data is None or len(data) < 20 or (len(data) - 8) % 12:
        return None
    extent = 0
    ids: set[int] = set()
    members: list[tuple[int, int, int]] = []
    for spec_id, offset, width in struct.iter_unpack("<III", memoryview(data)[8:]):
        if offset < extent or width == 0 or spec_id in ids:
            return None
        # DPC++ skips gaps between fields and can emit a sentinel descriptor
        # for trailing padding. Both occupy space in the defaults blob.
        extent = offset + width
        if spec_id != _NO_ID:
            ids.add(spec_id)
            members.append((spec_id, offset, width))
    return _SpecializationLayout(tuple(members), extent) if members else None


@dataclass(frozen=True)
class _LocalSpecialization:
    name: str
    layout: _SpecializationLayout
    default: str | None

    def member_defaults(
        self, used_ids: Set[int], *, scalars: bool = False
    ) -> list[SyclSpecMemberDefault]:
        value = self.default
        if value is None or (len(self.layout.members) < 2 and not scalars):
            return []
        return [
            {"offset": offset, "value": value[2 * offset : 2 * (offset + width)]}
            for spec_id, offset, width in self.layout.members
            if spec_id in used_ids
        ]


def _defaults(
    blob: bytes | None, order: list[tuple[str, _SpecializationLayout | None]]
) -> tuple[dict[str, str | None], list[_LocalSpecialization]]:
    """Each constant's default bytes (hex) from the ``all`` blob, which holds
    the constants' values one after another in element-id order."""
    unknown: dict[str, str | None] = dict.fromkeys(name for name, _ in order)
    known = [(name, layout) for name, layout in order if layout is not None]
    if len(known) != len(order):
        return unknown, []
    if blob is not None and sum(layout.size for _, layout in known) != len(blob):
        blob = None
    out = unknown.copy()
    at = 0
    last_id = -1
    seen: set[str] = set()
    constants: list[_LocalSpecialization] = []
    for name, layout in sorted(known, key=lambda item: item[1].first_id):
        spec_id = layout.first_id
        if spec_id <= last_id:
            return unknown, []
        last_id = max(layout.ids)
        # Distinct translation units can have the same local symbol spelling.
        value = blob[at : at + layout.size].hex() if blob is not None else None
        out[name] = None if name in seen else value
        constants.append(_LocalSpecialization(name, layout, value))
        seen.add(name)
        at += layout.size
    return out, constants


def _duplicate_specializations(
    constants: list[_LocalSpecialization],
) -> dict[int, _LocalSpecialization]:
    counts = Counter(item.name for item in constants)
    return {
        spec_id: item
        for item in constants
        if counts[item.name] > 1
        for spec_id in item.layout.ids
    }


def _properties(image: _Image, begin: int, end: int) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if end < begin or (end - begin) % _PROP_SIZE or end - begin > 1 << 20:
        return out
    for slot in range(begin, end, _PROP_SIZE):
        name_at = image.pointer(slot)
        raw = image.read(slot + 16, 16)
        name = image.cstr(name_at) if name_at is not None else None
        if name is None or raw is None:
            continue
        kind = struct.unpack_from("<I", raw)[0]
        size = struct.unpack_from("<Q", raw, 8)[0]
        out.append((name, (kind, image.pointer(slot + 8), size)))
    return out


def _finish_work_group(row: dict[str, Any]) -> None:
    # The runtime prefers the 64-bit array independently of property order.
    if _WG_WIDE in row:
        row[_WG] = row.pop(_WG_WIDE)
    if _WG not in row:
        row.pop(_WG_DIM, None)
        return
    sizes = row[_WG]
    # Unit extents may be padding. The array alone does not establish rank.
    dims = row.get(_WG_DIM)
    if (
        sizes is None
        or dims is None
        or len(dims) != 1
        or not 1 <= dims[0] <= len(sizes) <= 3
        or any(size <= 0 for size in sizes)
        or any(size != 1 for size in sizes[dims[0] :])
    ):
        dims = None
    row[_WG_DIM] = dims


@dataclass(frozen=True)
class _DeviceImage:
    target_at: int | None
    binary: tuple[int, int]
    entries: tuple[int | None, int | None]


def _entry_tables(
    image: _Image, property_starts: set[int]
) -> dict[tuple[int, int], _DeviceImage]:
    """Locate device-image descriptors by their relocated property-set bounds."""
    tables = {}
    for slot, start in image.rel.items():
        if start not in property_starts:
            continue
        end = image.pointer(slot + 8)
        if end is None or end <= start:
            continue
        descriptor_offsets = [
            offset
            for offset, header in _IMAGE_LAYOUTS
            if image.read(slot - offset, 3) == header
        ]
        if len(descriptor_offsets) != 1:
            continue
        binary_begin, binary_end = image.pointer(slot - 32), image.pointer(slot - 24)
        if binary_begin is None or binary_end is None or binary_end <= binary_begin:
            continue
        entry_begin, entry_end = image.pointer(slot - 16), image.pointer(slot - 8)
        if entry_begin is None and entry_end is None:
            # A literal null range is empty; absent relocations alone are
            # insufficient to establish that no entries were registered.
            if image.read(slot - 16, 16) == b"\0" * 16:
                entry_begin = entry_end = 0
        tables[start, end] = _DeviceImage(
            image.pointer(slot - descriptor_offsets[0] + 8),
            (binary_begin, binary_end),
            (entry_begin, entry_end),
        )
    return tables


def _read_image_evidence(
    image: _Image,
    descriptor: _DeviceImage,
    kernels: set[str] | None,
    registered_entries: set[str] | None,
    row: dict[str, Any],
    local_constants: dict[int, _LocalSpecialization],
) -> None:
    if descriptor.target_at is None:
        return
    target = image.cstr(descriptor.target_at, limit=128)
    if not target or target == "unknown":
        return
    begin, end = descriptor.binary
    header = image.read(begin, min(20, end - begin)) or b""
    compressed = header.startswith(ZSTD_MAGIC)
    recognized = (
        compressed
        or is_zebin_header(header)
        or (target == CUDA_TARGET and is_cuda_fatbinary(header))
        or (target == _OPENCL_CPU_TARGET and is_opencl_cpu_header(header))
        or header.startswith(_SPIRV_MAGICS)
    )
    payload = (
        image.read(begin, end - begin)
        if recognized and end - begin <= MAX_IMAGE_BYTES
        else None
    )
    if compressed and payload is not None:
        payload = decompress_sycl_payload(payload)
    if payload and row.get("aspects"):
        stamped, layout = image_aspect_layout(payload)
        if stamped:
            row["aspect_layout"] = [int(layout)] if layout is not None else None
    decoded_header = (payload or header)[:20]
    if target == CUDA_TARGET:
        row["kernel_arguments"] = _cuda_image_arguments(payload, kernels)
    elif is_zebin_header(decoded_header) or (
        target == "spir64_gen" and not decoded_header.startswith(_SPIRV_MAGICS)
    ):
        row["kernel_arguments"] = _zebin_image_arguments(target, payload, kernels)
    elif target == _OPENCL_CPU_TARGET and not decoded_header.startswith(_SPIRV_MAGICS):
        row["kernel_arguments"] = {
            "target": target,
            "format": "opencl-cpu-aot",
            "arguments": _registered_arguments(
                payload, kernels, read_opencl_cpu_arguments
            ),
        }
    else:
        _read_spirv_evidence(
            target, payload, kernels, registered_entries, row, local_constants
        )


def _read_spirv_evidence(
    target: str,
    payload: bytes | None,
    kernels: set[str] | None,
    registered_entries: set[str] | None,
    row: dict[str, Any],
    local_constants: dict[int, _LocalSpecialization],
) -> None:
    row["kernel_arguments"] = {
        "target": target,
        "arguments": _registered_arguments(payload, kernels, read_kernel_arguments),
    }
    if not payload or kernels is None:
        return
    if kernels and (modes := read_spirv_execution_modes(payload)) is not None:
        row["kernel_execution_modes"] = {
            name: values for name, values in modes.items() if name in kernels
        }
    linkage = read_kernel_linkage(payload, parameter_extensions=True)
    # The entry table can include a device export omitted by its properties.
    if linkage is not None and kernels <= linkage.entries.union(linkage.exports):
        facts: dict[str, Any] = {
            "target": target,
            "registered": None
            if registered_entries is None
            else bool(registered_entries),
            "exports": linkage.exports,
            "parameter_extensions_observed": True,
            "kernels": {
                name: calls for name, calls in linkage.calls.items() if name in kernels
            },
        }
        if linkage.export_signatures:
            facts["export_signatures"] = linkage.export_signatures
        if linkage.import_signatures:
            facts["import_signatures"] = linkage.import_signatures
        row["kernel_linkage"] = facts
    if kernels and local_constants:
        sizes, defaults, members = _kernel_specializations(
            payload, kernels, local_constants
        )
        if sizes:
            row["kernel_spec_sizes"] = sizes
        if defaults:
            row["kernel_spec_defaults"] = defaults
        if members:
            row["kernel_spec_default_members"] = members


_MemberDefaults = dict[str, dict[str, list[SyclSpecMemberDefault]]]


def _kernel_specializations(
    payload: bytes,
    kernels: set[str],
    local_constants: dict[int, _LocalSpecialization],
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, str]], _MemberDefaults]:
    uses = read_specialization_uses(payload, set(local_constants)) or {}
    sizes: dict[str, dict[str, int]] = {}
    defaults: dict[str, dict[str, str]] = {}
    members: _MemberDefaults = {}
    for kernel in sorted(kernels):
        used = uses.get(kernel) or set()
        constants = {local_constants[spec_id] for spec_id in used}
        counts = Counter(item.name for item in constants)
        unique = [item for item in constants if counts[item.name] == 1]
        if unique:
            sizes[kernel] = {item.name: item.layout.size for item in unique}
        complete = {
            item.name: item.default
            for item in unique
            if item.default is not None and item.layout.ids <= used
        }
        if complete:
            defaults[kernel] = complete
        for item in unique:
            if records := item.member_defaults(used):
                members.setdefault(kernel, {})[item.name] = records
    return sizes, defaults, members


def _registered_arguments(
    payload: bytes | None,
    kernels: set[str] | None,
    read: Callable[[bytes], dict[str, list[str] | None] | None],
) -> dict[str, list[str] | None] | None:
    if kernels is not None and not kernels:
        return {}
    if kernels and payload is not None:
        if (parsed := read(payload)) is not None:
            return {name: parsed.get(name) for name in kernels}
    return None


def _zebin_image_arguments(
    target: str, payload: bytes | None, kernels: set[str] | None
) -> dict[str, Any]:
    result: dict[str, Any] = {"target": target, "format": "zebin", "arguments": None}
    if payload is None:
        return result
    product, parsed = read_zebin_arguments(payload)
    if product:
        result["target"] = f"{target}@{product}"
        if kernels is not None and parsed is not None:
            result["arguments"] = {name: parsed.get(name) for name in kernels}
    return result


def _cuda_image_arguments(
    payload: bytes | None, kernels: set[str] | None
) -> dict[str, Any]:
    target, parsed = read_cuda_arguments(payload) if payload is not None else ("", None)
    return {
        "target": target or CUDA_TARGET,
        "format": "cubin",
        "arguments": (
            {name: parsed.get(name) for name in kernels}
            if kernels is not None and parsed is not None
            else None
        ),
    }


def _entry_names(image: _Image, begin: int | None, end: int | None) -> set[str] | None:
    """Walk either generation of DPC++ host registration entries."""
    if begin is None or end is None or not 0 <= end - begin <= 1 << 20:
        return None
    if begin == end:
        return set()
    new = image.read(begin, len(_NEW_ENTRY_HEADER)) == _NEW_ENTRY_HEADER
    stride, name_slot = (56, 24) if new else (32, 8)
    if (end - begin) % stride:
        return None
    names = set()
    for slot in range(begin, end, stride):
        target = image.pointer(slot + name_slot)
        name = image.cstr(target) if target is not None else None
        if name is None:
            return None
        names.add(name)
    return names


def read_sycl_kernel_requirements(elf: ELFFile) -> list[dict[str, Any]] | None:
    """One row per device image: its kernels, launch requirements, device
    globals and specialization constants (name -> byte size). Registration
    links an explicit specialization-constant count to a device image.

    ``None`` when the object is not read (not x86-64 ELF64) or holds no
    property sets; a row's requirement is absent when the image has none.
    """
    if elf.elfclass != 64 or not elf.little_endian or elf["e_machine"] != "EM_X86_64":
        return None
    image = _Image(elf)
    sets: list[tuple[int, str, int, int]] = []
    for slot, target in sorted(image.rel.items()):
        if image.read(target, 5) != b"SYCL/":
            continue
        begin, end = image.pointer(slot + 8), image.pointer(slot + 16)
        name = image.cstr(target, limit=512)
        if name is None:
            continue
        if begin is None or end is None:
            # Unreadable bounds: kept (end < begin reads nothing) so the set's
            # image still sees it, and an export set reads as not read.
            begin, end = 0, -1
        sets.append((slot, name, begin, end))
    if not sets:
        return None
    # A descriptor gives exact boundaries even when arrays are adjacent.
    tables = _entry_tables(image, {entry[0] for entry in sets})
    starts = {start for start, _ in tables}
    groups: list[list[tuple[int, str, int, int]]] = []
    for entry in sets:
        if (
            groups
            and entry[0] not in starts
            and entry[0] == groups[-1][-1][0] + _SET_SIZE
        ):
            groups[-1].append(entry)
        else:
            groups.append([entry])
    rows: list[dict[str, Any]] = []
    for group in groups:
        row: dict[str, Any] = {"kernels": []}
        order: list[tuple[str, _SpecializationLayout | None]] = []
        blob: bytes | None = None
        exports_read = True
        declared_imports: set[str] | None = set()
        spec_constants_read = True
        kernel_names: set[str] | None = None
        argument_masks: dict[str, tuple[bool, ...] | None] = {}
        masks_read = True
        for _slot, name, begin, end in group:
            props = _properties(image, begin, end)
            complete = len(props) * _PROP_SIZE == end - begin
            if name == _EXPORTED and not complete:
                # Bad bounds or an unreadable entry: the list is not known.
                exports_read = False
            if name == _IMPORTED and declared_imports is not None:
                if complete:
                    declared_imports.update(prop for prop, _ in props)
                else:
                    declared_imports = None
            if name == _KERNELS and not complete:
                masks_read = False
            if name == _SPEC and not complete:
                spec_constants_read = False
            if name == _KERNEL_NAMES:
                if complete:
                    kernel_names = {prop for prop, _ in props}
                else:
                    row["registered_kernel_count"] = None
            for prop, (kind, value, size) in props:
                if name == _KERNELS:
                    row["kernels"].append(prop)
                    argument_masks[prop] = decode_argument_mask(
                        image.read(value, size)
                        if kind == _TYPE_BYTES and value is not None
                        else None
                    )
                elif name == _REQUIREMENTS and (prop in _SIZED or prop in _SCALAR):
                    # None: present, value unreadable
                    row[prop] = _value(image, prop, kind, value, size)
                elif name == _EXPORTED:
                    row.setdefault("exported_symbols", []).append(prop)
                elif name == _GLOBALS:
                    row.setdefault("device_globals", {})[prop] = _device_global_size(
                        image, kind, value, size
                    )
                elif name == _SPEC:
                    # ``uid<translation-unit hash>___<symbol>``: the hash
                    # differs between builds. Local constants can share a symbol.
                    _uid, sep, symbol = prop.partition("___")
                    name_key = symbol if sep else prop
                    layout = _specialization_layout(image, kind, value, size)
                    sized = layout.size if layout else None
                    sizes = row.setdefault("spec_constants", {})
                    sizes[name_key] = (
                        sized if sizes.get(name_key, sized) == sized else None
                    )
                    order.append((name_key, layout))
                elif name == _SPEC_DEFAULTS and prop == "all" and value and size > 8:
                    data = image.read(value, size) if kind == _TYPE_BYTES else None
                    blob = data[8:] if data else None
        local_constants = {}
        if order:
            defaults, constants = _defaults(blob, order)
            row["spec_defaults"] = defaults
            if spec_constants_read:
                local_constants = _duplicate_specializations(constants)
                for item in constants:
                    if defaults[item.name] is not None and (
                        members := item.member_defaults(item.layout.ids, scalars=True)
                    ):
                        row.setdefault("spec_default_members", {})[item.name] = members
        _finish_work_group(row)
        # Set on a read image: [] is "exports nothing" (a static build, or
        # every SYCL_EXTERNAL gone), absent is "not read" (a failed read).
        if exports_read:
            row["exported_symbols"] = sorted(row.get("exported_symbols", ()))
        else:
            row.pop("exported_symbols", None)
        table = tables.get((group[0][0], group[-1][0] + _SET_SIZE))
        registered_entries = (
            _entry_names(image, *table.entries) if table is not None else None
        )
        if not spec_constants_read:
            row["spec_constant_count"] = None
        elif table is not None:
            row["spec_constant_count"] = [len(order)]
        if kernel_names is None and table is not None:
            if registered_entries is not None and exports_read:
                kernel_names = registered_entries.difference(row["exported_symbols"])
            else:
                row["registered_kernel_count"] = None
        if kernel_names is not None:
            row["kernels"] = sorted(kernel_names)
            # Missing on old snapshots which only read the optimization map.
            row["registered_kernel_count"] = [len(kernel_names)]
        else:
            row["kernels"].sort()
        if table is not None:
            _read_image_evidence(
                image, table, kernel_names, registered_entries, row, local_constants
            )
            if masks_read and "kernel_arguments" in row:
                place_arguments(row["kernel_arguments"], argument_masks)
        if "kernel_linkage" in row:
            row["kernel_linkage"]["declared_imports"] = (
                sorted(declared_imports) if declared_imports is not None else None
            )
        rows.append(row)
    return rows
