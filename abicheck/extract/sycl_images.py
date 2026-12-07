# SPDX-License-Identifier: Apache-2.0
"""Read SPIR-V target evidence from ELF sections without loading the library."""

from __future__ import annotations

import re
import struct
from typing import Any

from elftools.elf.elffile import ELFFile

_PREFIX = "__CLANG_OFFLOAD_BUNDLE__sycl-"
_TARGET = re.compile(r"(?:spir(?:v)?(?:32|64)?|nvptx64|amdgcn)(?:[-_][\w.-]+)?")


def _spirv_target(elf: ELFFile, size: int, order: str) -> str:
    """Read OpMemoryModel from the module preamble. Physical32/64 identify SPIR width."""
    remaining = size - 20
    for _ in range(4096):
        if remaining < 4:
            break
        word = elf.stream.read(4)
        if len(word) != 4:
            break
        (instruction,) = struct.unpack(order + "I", word)
        length, opcode = instruction >> 16, instruction & 0xFFFF
        if not length or length * 4 > remaining:
            break
        if opcode == 14 and length == 3:
            operands = elf.stream.read(8)
            if len(operands) == 8:
                address, memory = struct.unpack(order + "II", operands)
                if memory == 2:  # OpenCL
                    return {1: "spir", 2: "spir64"}.get(address, "")
            break
        elf.stream.seek(4 * (length - 1), 1)
        remaining -= 4 * length
    return ""


# An AOT image is a native ELF object; its e_machine names the target. Only
# the x86-64 CPU target is mapped: Intel GPU AOT images of different devices
# share one e_machine, so their target stays unknown rather than merged.
# Only an offload-named section is read this way: any other embedded ELF is
# not a device image.
_AOT_MACHINE = {62: "spir64_x86_64"}


def _aot_target(header: bytes) -> str:
    if header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        return ""
    order = "<" if header[5] == 1 else ">"
    (machine,) = struct.unpack(order + "H", header[18:20])
    return _AOT_MACHINE.get(machine, "")


# LLVM's OffloadBinary (``.llvm.offloading`` in a relocatable object built
# by the new offload driver): a header, then entries naming each image's kind
# and its string table, whose ``triple`` names the target. Version 1 has one
# entry per binary and (key, value) string offsets; version 2 counts entries
# and adds each value's size. Several binaries may follow one another.
_OFFLOAD_MAGIC = b"\x10\xff\x10\xad"
_OFFLOAD_KIND = {
    1: "ELF",
    2: "LLVM bitcode",
    3: "cubin",
    4: "fatbinary",
    5: "PTX",
    6: "SPIR-V",
}


def _cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\0", offset)
    return data[offset:end].decode("utf-8", "replace") if 0 <= offset < end else ""


def _offload_strings(
    data: bytes, version: int, offset: int, count: int
) -> dict[str, str]:
    stride = 24 if version >= 2 else 16
    out = {}
    for i in range(min(count, 256)):
        at = offset + stride * i
        if at + stride > len(data):
            break
        if version >= 2:
            key, value, size = struct.unpack_from("<QQQ", data, at)
            text = data[value : value + size].decode("utf-8", "replace")
        else:
            key, value = struct.unpack_from("<QQ", data, at)
            text = _cstr(data, value)
        out[_cstr(data, key)] = text
    return out


# The entry's offload kind (producer): LLVM's OffloadKind is an enum in
# version 1 (OpenMP 1, CUDA 2, HIP 3, SYCL 4) and a bit mask in version 2
# (OpenMP 1, CUDA 2, HIP 4, SYCL 8; icpx 2026.2 writes 8).


def _is_sycl(version: int, producer: int) -> bool:
    return producer == 4 if version == 1 else bool(producer & 8)


def _is_other(version: int, producer: int) -> bool:
    """Known OpenMP/CUDA/HIP producer (not SYCL)."""
    if version == 1:
        return producer in (1, 2, 3)
    return bool(producer & 7) and not producer & 8


_UNKNOWN_OFFLOAD = {"section": ".llvm.offloading", "target": "", "format": "unknown"}


def _offload_entry(blob: bytes, version: int, e: int) -> dict[str, str] | None:
    """One entry as an image; ``None`` for another producer's (OpenMP, CUDA, HIP)."""
    kind, producer, _flags, strings, nstrings = struct.unpack_from("<HHIQQ", blob, e)
    if _is_other(version, producer) and not _is_sycl(version, producer):
        return None
    triple = _offload_strings(blob, version, strings, nstrings).get("triple", "")
    target = triple.split("-", 1)[0]
    return {
        "section": ".llvm.offloading",
        "target": target if _TARGET.fullmatch(target) else "",
        "format": _OFFLOAD_KIND.get(kind, "unknown"),
    }


def read_offload_binaries(data: bytes) -> list[dict[str, str]]:
    """The SYCL images an OffloadBinary section holds: target from each triple.

    Entries another offload producer (OpenMP, CUDA, HIP) wrote are not SYCL
    images and are skipped. When parsing stops before the section's end (an
    unsupported or truncated binary, a truncated entry table, the entry
    limit), one image with no target is added (coverage unknown) beside what
    was read, never a guessed target.
    """
    images: list[dict[str, str]] = []
    at, complete, binaries = 0, True, 0
    while at < len(data):
        if at + 32 > len(data) or data[at : at + 4] != _OFFLOAD_MAGIC:
            # Padding between binaries is zero; anything else is unread.
            complete = complete and not data[at:].strip(b"\0")
            break
        version, size, entries, count = struct.unpack_from("<IQQQ", data, at + 4)
        blob = data[at : at + size]
        if version not in (1, 2) or size < 32 or len(blob) < size:
            complete = False
            break
        binaries += 1
        n = count if version >= 2 else 1
        complete = complete and n <= 256
        for i in range(min(n, 256)):
            e = entries + 40 * i
            if e + 40 > len(blob):
                complete = False
                break
            if (image := _offload_entry(blob, version, e)) is not None:
                images.append(image)
        at += (size + 7) & ~7
    if complete and binaries:
        return images
    return [*images, dict(_UNKNOWN_OFFLOAD)]


def _classify(elf: ELFFile, section: Any, candidate: bool) -> tuple[str, str]:
    """(format, target) of one section's contents; ("unknown", "") if neither."""
    size = section["sh_size"]
    if section["sh_type"] != "SHT_PROGBITS" or size < 20 or section["sh_flags"] & 0x800:
        return "unknown", ""
    elf.stream.seek(section["sh_offset"])
    header = elf.stream.read(20)
    if len(header) != 20:
        return "unknown", ""
    if candidate and (aot := _aot_target(header)):
        return "ELF", aot
    for order in ("<", ">"):
        magic, version, _, bound, schema = struct.unpack(order + "5I", header)
        if (
            magic == 0x07230203
            and version >> 16 == 1
            and bound
            and schema == 0
            and size % 4 == 0
        ):
            return "SPIR-V", _spirv_target(elf, size, order)
    return "unknown", ""


def read_sycl_images(elf: ELFFile) -> list[dict[str, str]]:
    images = []
    for section in elf.iter_sections():
        name = getattr(section, "name", "")
        if name == ".llvm.offloading" and section["sh_type"] != "SHT_NOBITS":
            images += read_offload_binaries(section.data())
            continue
        candidate = bool(
            _TARGET.fullmatch(name)
            or name.startswith(_PREFIX)
            or name == ".llvm.offloading"
        )
        fmt, target = _classify(elf, section, candidate)
        if candidate or target:
            images.append({"section": name, "target": target, "format": fmt})
    return images


def read_sycl(elf: ELFFile) -> tuple[list[dict[str, str]], list[dict[str, Any]] | None]:
    """The embedded image inventory and the images' kernel requirements."""
    from .sycl_hcf import read_hcf
    from .sycl_properties import read_sycl_kernel_requirements

    images, rows = read_sycl_images(elf), read_sycl_kernel_requirements(elf)
    # AdaptiveCpp's single-pass container, beside or instead of DPC++'s.
    hcf_images, hcf_rows = read_hcf(elf)
    if hcf_images:
        images += hcf_images
        rows = (rows or []) + hcf_rows
    return images, rows
