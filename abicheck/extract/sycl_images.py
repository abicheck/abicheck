# SPDX-License-Identifier: Apache-2.0
"""Read DPC++ device images and SPIR-V kernel entry points from host ELF."""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from typing import TYPE_CHECKING

import zstandard
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from .elf_string_table import buffered_string_table, string_table_of
from .elf_symbol_fastpath import iter_local_object_spans
from .sycl_offload_binary import read_offload_binaries as read_offload_binaries

if TYPE_CHECKING:
    from ..model.elf_facts import ElfMetadata

_PREFIX = "__CLANG_OFFLOAD_BUNDLE__sycl-"
_TARGET = re.compile(r"(?:spir(?:v)?(?:32|64)?|nvptx64|amdgcn)(?:[-_][\w.-]+)?")
_PAYLOAD_SYMBOL = re.compile(r"\.sycl_offloading\.\d+\.data")
_SPIRV_ORDER = {b"\x03\x02\x23\x07": "<", b"\x07\x23\x02\x03": ">"}
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_MAX_SECTION = 128 * 1024 * 1024
_MAX_IMAGE = 64 * 1024 * 1024


def _section_candidate(name: str) -> bool:
    return bool(
        _TARGET.fullmatch(name)
        or name.startswith(_PREFIX)
        or name == ".llvm.offloading"
    )


def _symbol_spans(
    elf: ELFFile,
    section_indices: set[int],
) -> dict[int, set[tuple[int, int]]]:
    """The wrapper's local sized symbols delimit payloads within a section."""
    table = elf.get_section_by_name(".symtab")
    if not isinstance(table, SymbolTableSection):
        return {}
    strtab = string_table_of(table)
    entries = iter_local_object_spans(table, elf)
    if entries is None or strtab is None:
        return {}
    spans: dict[int, set[tuple[int, int]]] = defaultdict(set)
    with buffered_string_table(strtab):
        for name_offset, index, start, size in entries:
            if index in section_indices and _PAYLOAD_SYMBOL.fullmatch(
                strtab.get_string(name_offset)
            ):
                spans[index].add((start, size))
    return spans


def _indexed_payloads(
    section_data: bytes,
    base: int,
    spans: set[tuple[int, int]],
) -> list[bytes] | None:
    """Check bounds and reject uncovered bytes other than linker zero padding."""
    end = 0
    payloads = []
    for address, size in sorted(spans):
        start = address - base
        if (
            start < end
            or start + size > len(section_data)
            or any(section_data[end:start])
        ):
            return None
        end = start + size
        payloads.append(section_data[start:end])
    return None if any(section_data[end:]) else payloads


def _decompress(frame: bytes) -> bytes | None:
    try:
        params = zstandard.get_frame_parameters(frame)
        if params.window_size > _MAX_IMAGE:
            return None
        if (
            params.content_size != zstandard.CONTENTSIZE_UNKNOWN
            and params.content_size > _MAX_IMAGE
        ):
            return None
        return zstandard.ZstdDecompressor().decompress(
            frame,
            max_output_size=_MAX_IMAGE,
            allow_extra_data=False,
        )
    except zstandard.ZstdError:
        return None


def _entry_name(data: bytes, order: str) -> str | None:
    # Literal strings are packed low byte first in each 32-bit word.
    if order == ">":
        data = b"".join(data[i : i + 4][::-1] for i in range(0, len(data), 4))
    name, terminator, _ = data.partition(b"\0")
    if not name or not terminator:
        return None
    try:
        return name.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _spirv_entries(data: bytes, order: str) -> tuple[str, set[str] | None]:
    """Read the OpenCL memory model and OpEntryPoint Kernel instructions."""
    target = ""
    kernels: set[str] = set()
    pos = 20
    while pos < len(data):
        (word,) = struct.unpack_from(order + "I", data, pos)
        words, opcode = word >> 16, word & 0xFFFF
        end = pos + 4 * words
        if not words or end > len(data):
            return target, None
        if opcode == 14 and words == 3:
            addressing, memory = struct.unpack_from(order + "II", data, pos + 4)
            if memory == 2:  # OpenCL
                target = {1: "spir", 2: "spir64"}.get(addressing, "")
        elif opcode == 15:
            if words < 4:
                return target, None
            (model,) = struct.unpack_from(order + "I", data, pos + 4)
            if model == 6:  # Kernel
                name = _entry_name(data[pos + 12 : end], order)
                if name is None:
                    return target, None
                kernels.add(name)
        pos = end
    return target, kernels if target else None


# Device-specific GPU AOT formats may share a machine number. Only the
# x86-64 CPU AOT machine establishes a target here.
_AOT_MACHINE = {62: "spir64_x86_64"}


def _aot_target(header: bytes) -> str:
    if header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        return ""
    order = "<" if header[5] == 1 else ">"
    (machine,) = struct.unpack(order + "H", header[18:20])
    return _AOT_MACHINE.get(machine, "")


def _image(data: bytes, known_section: bool) -> tuple[str, str, set[str] | None]:
    compressed = known_section and data.startswith(_ZSTD_MAGIC)
    if compressed:
        data = _decompress(data) or b""
    if len(data) < 20:
        return "", "unknown", None
    if known_section and (target := _aot_target(data[:20])):
        return target, "Zstd+ELF" if compressed else "ELF", None
    order = _SPIRV_ORDER.get(data[:4])
    if order and len(data) % 4 == 0:
        _, version, _, bound, schema = struct.unpack_from(order + "5I", data)
        if version >> 16 == 1 and bound and schema == 0:
            target, kernels = _spirv_entries(data, order)
            return target, "Zstd+SPIR-V" if compressed else "SPIR-V", kernels
    return "", "unknown", None


def _inventory(
    elf: ELFFile,
) -> tuple[list[dict[str, str]], bool, set[str] | None]:
    sections = list(elf.iter_sections())
    names = {i for i, sec in enumerate(sections) if _section_candidate(sec.name)}
    spans = _symbol_spans(elf, names) if names else {}
    images = []
    kernels: set[str] = set()
    complete = True
    for index, sec in enumerate(sections):
        known = index in names
        size = sec["sh_size"]
        if (
            sec.name == ".llvm.offloading"
            and sec["sh_type"] != "SHT_NOBITS"
            and size <= _MAX_SECTION
        ):
            wrapped = read_offload_binaries(sec.data())
            images.extend(wrapped)
            if wrapped:
                complete = False  # wrapper metadata alone cannot prove kernel identity
            continue
        if (
            sec["sh_type"] != "SHT_PROGBITS"
            or sec["sh_flags"] & 0x800
            or not 20 <= size <= _MAX_SECTION
        ):
            if known:
                images.append({"section": sec.name, "target": "", "format": "unknown"})
                complete = False
            continue
        elf.stream.seek(sec["sh_offset"])
        if not known and elf.stream.read(4) not in _SPIRV_ORDER:
            continue
        elf.stream.seek(sec["sh_offset"])
        data = elf.stream.read(size)
        indexed = spans.get(index)
        payloads = None
        if len(data) == size:
            payloads = (
                _indexed_payloads(data, sec["sh_addr"], indexed) if indexed else [data]
            )
        if payloads is None:
            images.append({"section": sec.name, "target": "", "format": "unknown"})
            complete = False
            continue
        for payload in payloads:
            target, fmt, entries = _image(payload, known)
            if known or target:
                row = {"section": sec.name, "target": target, "format": fmt}
                if indexed:
                    row["image_indexed"] = "yes"
                images.append(row)
                if not indexed or entries is None:
                    complete = False
                else:
                    kernels.update(entries)
    return images, bool(spans), kernels if complete else None


def read_sycl_images(elf: ELFFile) -> list[dict[str, str]]:
    return _inventory(elf)[0]


def attach_sycl_evidence(elf: ELFFile, metadata: ElfMetadata) -> None:
    """Keep executable entry points distinct from host launch properties."""
    from .sycl_hcf import read_hcf
    from .sycl_properties import read_sycl_kernel_requirements

    images, indexed, kernels = _inventory(elf)
    properties = read_sycl_kernel_requirements(elf)
    hcf_images, hcf_properties = read_hcf(elf)
    if hcf_images:
        images += hcf_images
        properties = (properties or []) + hcf_properties
        kernels = None  # the SPIR-V inventory excludes HCF code objects
    metadata.sycl_images = images
    metadata.sycl_kernel_requirements = properties
    if indexed:
        metadata.sycl_entry_points = {
            "kernels": None if kernels is None else sorted(kernels)
        }
    elif properties is not None:
        metadata.sycl_entry_points = {}
