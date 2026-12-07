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
_SPEC_DEFAULTS = "SYCL/specialization constants default values"
_EXPORTED = "SYCL/exported symbols"
_NO_ID = 0xFFFFFFFF  # a padding element of a composite constant
_NAME_LIMIT = 64 * 1024
_NAME_CHUNK_SIZE = 256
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
        out = bytearray()
        while len(out) < _NAME_LIMIT:
            size = min(_NAME_CHUNK_SIZE, _NAME_LIMIT - len(out))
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
    return int(
        sum(struct.unpack_from("<I", body, i + 8)[0] for i in range(0, len(body), 12))
    )


def _first_id(image: _Image, kind: int, value: int | None, size: int) -> int | None:
    """The lowest element id of a specialization constant (padding excluded)."""
    data = image.read(value, size) if kind == _TYPE_BYTES and value else None
    if data is None or len(data) < 20 or (len(data) - 8) % 12:
        return None
    ids = [struct.unpack_from("<I", data, i)[0] for i in range(8, len(data), 12)]
    real = [i for i in ids if i != _NO_ID]
    return min(real) if real else None


def _defaults(
    blob: bytes | None, order: list[tuple[int | None, str, int | None]]
) -> dict[str, str | None]:
    """Each constant's default bytes (hex) from the ``all`` blob, which holds
    the constants' values one after another in element-id order."""
    out: dict[str, str | None] = {name: None for _i, name, _s in order}
    if blob is None or any(i is None or s is None for i, _n, s in order):
        return out
    at = 0
    for _id, name, size in sorted(order, key=lambda e: e[0] or 0):
        assert size is not None
        if at + size > len(blob):
            return {name: None for _i, name, _s in order}
        out[name] = blob[at : at + size].hex()
        at += size
    return out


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
        name = image.cstr(target)
        if name is None or name[:5] != "SYCL/":
            continue
        if begin is None or end is None:
            # Unreadable bounds: kept (end < begin reads nothing) so the set's
            # image still sees it, and an export set reads as not read.
            begin, end = 0, -1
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
        order: list[tuple[int | None, str, int | None]] = []
        blob: bytes | None = None
        exports_read = True
        for _slot, name, begin, end in group:
            props = _properties(image, begin, end)
            if name == _EXPORTED and len(props) * _PROP_SIZE != end - begin:
                # Bad bounds or an unreadable entry: the list is not known.
                exports_read = False
            for prop, (kind, value, size) in props:
                if name == _KERNELS:
                    row["kernels"].append(prop)
                elif name == _REQUIREMENTS and (prop in _SIZED or prop in _SCALAR):
                    key = "reqd_work_group_size" if prop in _SIZED_WG else prop
                    # None: present, value unreadable
                    row[key] = _value(image, prop, kind, value, size)
                elif name == _EXPORTED:
                    row.setdefault("exported_symbols", []).append(prop)
                elif name == _GLOBALS:
                    row.setdefault("device_globals", {})[prop] = _sized(
                        image, name, kind, value, size
                    )
                elif name == _SPEC:
                    # ``uid<translation-unit hash>___<symbol>``: the hash
                    # differs between builds, the symbol names the constant.
                    _uid, sep, symbol = prop.partition("___")
                    sized = _sized(image, name, kind, value, size)
                    row.setdefault("spec_constants", {})[symbol if sep else prop] = (
                        sized
                    )
                    order.append(
                        (
                            _first_id(image, kind, value, size),
                            symbol if sep else prop,
                            sized,
                        )
                    )
                elif name == _SPEC_DEFAULTS and prop == "all" and value and size > 8:
                    data = image.read(value, size) if kind == _TYPE_BYTES else None
                    blob = data[8:] if data else None
        if order:
            row["spec_defaults"] = _defaults(blob, order)
        row["kernels"].sort()
        # Set on a read image: [] is "exports nothing" (a static build, or
        # every SYCL_EXTERNAL gone), absent is "not read" (a failed read).
        if exports_read:
            row["exported_symbols"] = sorted(row.get("exported_symbols", ()))
        else:
            row.pop("exported_symbols", None)
        rows.append(row)
    return rows
