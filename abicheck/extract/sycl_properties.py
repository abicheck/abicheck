# SPDX-License-Identifier: Apache-2.0
"""Read the DPC++ device-image property sets from a host ELF.

The DPC++ offload wrapper describes each embedded device image with property
sets (``sycl/detail/pi.h``: ``_pi_device_binary_property_set_struct`` and
``_pi_device_binary_property_struct``) placed in host data. The runtime reads
them before a launch: ``SYCL/device requirements`` lists the aspects and
fixed work-group / sub-group sizes the image's kernels need, and ``SYCL/kernel
param opt`` names the image's kernels. A launch on a device or with a size
the requirements exclude fails, so these are part of what the library offers.

The structures hold pointers, so in a shared object every pointer field is a
relative relocation; the reader finds a property set as three consecutive
relocated words whose first points at a ``SYCL/`` name. Only x86-64 ELF64 is
read (``R_X86_64_RELATIVE``); any other object answers ``None``: not read.
"""

from __future__ import annotations

import struct
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

__all__ = ["read_sycl_kernel_requirements"]

_R_X86_64_RELATIVE = 8
_SET_SIZE = 24  # name, begin, end
_PROP_SIZE = 32  # name, value, type (u32 + pad), size (u64)
_TYPE_UINT32, _TYPE_BYTES, _TYPE_STRING = 1, 2, 3
_REQUIREMENTS = "SYCL/device requirements"
_KERNELS = "SYCL/kernel param opt"
_GLOBALS = "SYCL/device globals"
_SPEC = "SYCL/specialization constants"
# Requirement name -> element width of its byte-array value.
_SIZED = {
    "aspects": 4,
    "reqd_work_group_size": 4,
    "reqd_work_group_size_uint64_t": 8,
}
_SCALAR = ("reqd_sub_group_size",)
_SIZED_WG = ("reqd_work_group_size", "reqd_work_group_size_uint64_t")


class _Image:
    def __init__(self, elf: ELFFile) -> None:
        self.elf = elf
        self.loads = [seg for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"]
        self.rel: dict[int, int] = {}
        for section in elf.iter_sections():
            if isinstance(section, RelocationSection) and section.is_RELA():
                for reloc in section.iter_relocations():
                    if reloc["r_info_type"] == _R_X86_64_RELATIVE:
                        self.rel[reloc["r_offset"]] = reloc["r_addend"]

    def read(self, address: int, size: int) -> bytes | None:
        for seg in self.loads:
            start = seg["p_vaddr"]
            if start <= address and address + size <= start + seg["p_filesz"]:
                self.elf.stream.seek(seg["p_offset"] + address - start)
                data = self.elf.stream.read(size)
                return data if len(data) == size else None
        return None

    def cstr(self, address: int) -> str | None:
        data = self.read(address, 1)
        out = bytearray()
        while data and data != b"\0" and len(out) < 512:
            out += data
            address += 1
            data = self.read(address, 1)
        if not out or any(c < 32 or c > 126 for c in out):
            return None
        return out.decode()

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


def _sized(
    image: _Image, set_name: str, kind: int, value: int | None, size: int
) -> int | None:
    """The byte size a device-global or specialization-constant entry gives.

    A device global's value is ``{u32 size, u32 device_image_scope}``; a
    specialization constant's is one ``{u32 id, u32 offset, u32 size}`` per
    scalar element, so the constant's size is their sum.
    """
    if kind != _TYPE_BYTES or value is None or size < 12:
        return None
    data = image.read(value, size)
    if data is None:
        return None
    body = data[8:]
    if set_name == _GLOBALS:
        return int(struct.unpack_from("<I", body)[0])
    if len(body) % 12:
        return None
    return sum(
        struct.unpack_from("<I", body, i + 8)[0] for i in range(0, len(body), 12)
    )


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


def read_sycl_kernel_requirements(elf: ELFFile) -> list[dict[str, Any]] | None:
    """One row per device image: its kernels, launch requirements, device
    globals and specialization constants (name -> byte size).

    ``None`` when the object is not read (not x86-64 ELF64) or holds no
    property sets; a row's requirement is absent when the image has none.
    """
    if elf.elfclass != 64 or not elf.little_endian or elf["e_machine"] != "EM_X86_64":
        return None
    image = _Image(elf)
    sets: list[tuple[int, str, int, int]] = []
    for slot, target in sorted(image.rel.items()):
        begin, end = image.pointer(slot + 8), image.pointer(slot + 16)
        if begin is None or end is None:
            continue
        name = image.cstr(target)
        if name is not None and name[:5] == "SYCL/":
            sets.append((slot, name, begin, end))
    if not sets:
        return None
    # The sets of one image are one contiguous array.
    groups: list[list[tuple[int, str, int, int]]] = []
    for entry in sets:
        if groups and entry[0] == groups[-1][-1][0] + _SET_SIZE:
            groups[-1].append(entry)
        else:
            groups.append([entry])
    rows: list[dict[str, Any]] = []
    for group in groups:
        row: dict[str, Any] = {"kernels": []}
        for _slot, name, begin, end in group:
            for prop, (kind, value, size) in _properties(image, begin, end):
                if name == _KERNELS:
                    row["kernels"].append(prop)
                elif name == _REQUIREMENTS and (prop in _SIZED or prop in _SCALAR):
                    key = "reqd_work_group_size" if prop in _SIZED_WG else prop
                    # None: present, value unreadable
                    row[key] = _value(image, prop, kind, value, size)
                elif name == _GLOBALS:
                    row.setdefault("device_globals", {})[prop] = _sized(
                        image, name, kind, value, size
                    )
                elif name == _SPEC:
                    # ``uid<translation-unit hash>___<symbol>``: the hash
                    # differs between builds, the symbol names the constant.
                    _uid, sep, symbol = prop.partition("___")
                    row.setdefault("spec_constants", {})[symbol if sep else prop] = (
                        _sized(image, name, kind, value, size)
                    )
        row["kernels"].sort()
        rows.append(row)
    return rows
