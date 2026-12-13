# SPDX-License-Identifier: Apache-2.0
"""Read DPC++ device images and SPIR-V kernel entry points from host ELF."""

from __future__ import annotations

import re
import struct
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from ..model.sycl_facts import SpirvEntryPoints
from .elf_string_table import buffered_string_table, string_table_of
from .elf_symbol_fastpath import iter_local_object_spans
from .sycl_cuda_arguments import is_cuda_fatbinary, read_cuda_arguments
from .sycl_image_payload import ZSTD_MAGIC, decompress_sycl_payload
from .sycl_offload_binary import read_offload_binaries as read_offload_binaries
from .sycl_spirv_arguments import read_kernel_arguments
from .sycl_spirv_execution_modes import read_spirv_execution_modes
from .sycl_spirv_linkage import read_global_linkage, read_kernel_linkage
from .sycl_zebin_arguments import is_zebin_header, read_zebin_arguments

if TYPE_CHECKING:
    from ..model.elf_facts import ElfMetadata

_PREFIX = "__CLANG_OFFLOAD_BUNDLE__sycl-"
_TARGET = re.compile(r"(?:spir(?:v)?(?:32|64)?|nvptx64|amdgcn)(?:[-_][\w.-]+)?")
_PAYLOAD_SYMBOL = re.compile(r"\.sycl_offloading\.\d+\.data")
_SPIRV_ORDER = {b"\x03\x02\x23\x07": "<", b"\x07\x23\x02\x03": ">"}
_MAX_SECTION = 128 * 1024 * 1024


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


def _image(
    data: bytes, known_section: bool, *, indexed: bool = False
) -> tuple[str, str, set[str] | None]:
    payload, compressed = _image_payload(data, known_section)
    return _decoded_image(payload, known_section, indexed, compressed)


def _image_payload(data: bytes, known_section: bool) -> tuple[bytes, bool]:
    if known_section and data.startswith(ZSTD_MAGIC):
        return decompress_sycl_payload(data) or b"", True
    return data, False


def _decoded_image(
    data: bytes, known_section: bool, indexed: bool, compressed: bool
) -> tuple[str, str, set[str] | None]:
    if len(data) < 20:
        return "", "unknown", None
    if known_section and is_cuda_fatbinary(data):
        target, _ = read_cuda_arguments(data, include_layout=False)
        if target:
            return target, "Zstd+fatbinary" if compressed else "fatbinary", None
    if indexed and is_zebin_header(data[:20]):
        product, _ = read_zebin_arguments(data, include_layout=False)
        if product:
            return f"spir64_gen@{product}", "Zstd+ELF" if compressed else "ELF", None
    if known_section and (target := _aot_target(data[:20])):
        return target, "Zstd+ELF" if compressed else "ELF", None
    order = _SPIRV_ORDER.get(data[:4])
    if order and len(data) % 4 == 0:
        _, version, _, bound, schema = struct.unpack_from(order + "5I", data)
        if version >> 16 == 1 and bound and schema == 0:
            target, kernels = _spirv_entries(data, order)
            return target, "Zstd+SPIR-V" if compressed else "SPIR-V", kernels
    return "", "unknown", None


def standalone_spirv_entries(data: bytes) -> SpirvEntryPoints | None:
    """Read the named kernel and function inventory of an OpenCL SPIR-V module."""
    target, fmt, kernels = _image(data, False)
    if fmt != "SPIR-V" or not target or kernels is None:
        return None
    arguments = read_kernel_arguments(data)
    if arguments is not None:
        arguments = {kernel: arguments.get(kernel) for kernel in sorted(kernels)}
    linkage = read_kernel_linkage(data, parameter_extensions=True)
    global_linkage = read_global_linkage(data)
    exports = (
        {name: linkage.export_signatures.get(name) for name in linkage.exports}
        if linkage is not None
        else None
    )
    modes = read_spirv_execution_modes(data) if kernels else {}
    return SpirvEntryPoints(
        target,
        tuple(sorted(kernels)),
        arguments,
        exports,
        modes,
        global_imports=global_linkage.imports if global_linkage else None,
        global_exports=global_linkage.exports if global_linkage else None,
        global_import_builtins=(
            global_linkage.import_builtins if global_linkage else None
        ),
    )


def _legacy_spirv_payloads(data: bytes, alignment: int) -> list[bytes] | None:
    """Split a fully readable legacy section containing aligned raw modules."""
    # DPC++ also emits a complete, unpadded placeholder with no functions.
    if _image(data, True)[2] == set():
        return [data]
    payloads = []
    start = 0
    while start < len(data):
        order = _SPIRV_ORDER.get(data[start : start + 4])
        if order is None or len(data) - start < 20:
            return None
        pos = start + 20
        last = None
        while pos + 4 <= len(data):
            word = struct.unpack_from(order + "I", data, pos)[0]
            size, opcode = (word >> 16) * 4, word & 0xFFFF
            at_next_header = data[pos : pos + 4] in _SPIRV_ORDER
            if not size or (last == 56 and at_next_header):
                break
            if pos + size > len(data):
                return None
            last = opcode
            pos += size
        if last != 56:  # OpFunctionEnd, not an arbitrary cut inside a module
            return None
        payload = data[start:pos]
        if _image(payload, True)[2] is None:
            return None
        payloads.append(payload)
        if pos == len(data) or data[pos : pos + 4] in _SPIRV_ORDER:
            start = pos
            continue
        start = pos + (-pos % alignment)
        if start == pos or start > len(data) or any(data[pos:start]):
            return None
    return payloads


def _inventory(
    elf: ELFFile,
    *,
    legacy_properties: list[dict[str, Any]] | None = None,
    global_linkage: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, str]], bool, set[str] | None]:
    sections = list(elf.iter_sections())
    names = {i for i, sec in enumerate(sections) if _section_candidate(sec.name)}
    spans = _symbol_spans(elf, names) if names else {}
    images = []
    kernels: set[str] = set()
    complete = True
    framed = bool(spans)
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
        legacy = False
        if len(data) == size:
            if indexed:
                payloads = _indexed_payloads(data, sec["sh_addr"], indexed)
            else:
                payloads = [data]
                align = sec["sh_addralign"]
                if sec.name.startswith(_PREFIX) and align in (4, 8, 16):
                    legacy_payloads = _legacy_spirv_payloads(data, align)
                    if legacy_payloads is not None:
                        payloads = legacy_payloads
                        legacy = framed = True
                    elif data[:4] in _SPIRV_ORDER and _image(data, True)[2] is None:
                        payloads = None
                        framed = True
        if payloads is None:
            images.append({"section": sec.name, "target": "", "format": "unknown"})
            complete = False
            continue
        for payload in payloads:
            code, compressed = _image_payload(payload, known)
            target, fmt, entries = _decoded_image(
                code, known, bool(indexed), compressed
            )
            if known or target:
                row = {"section": sec.name, "target": target, "format": fmt}
                if indexed:
                    row["image_indexed"] = "yes"
                images.append(row)
                if global_linkage is not None and entries is not None:
                    image_linkage = read_global_linkage(code)
                    global_linkage.append(
                        {
                            "target": target,
                            "kernels": sorted(entries),
                            "imports": image_linkage.imports if image_linkage else None,
                            "exports": image_linkage.exports if image_linkage else None,
                            "import_builtins": (
                                image_linkage.import_builtins if image_linkage else None
                            ),
                        }
                    )
                if (not indexed and not legacy) or entries is None:
                    complete = False
                else:
                    kernels.update(entries)
                    if legacy and entries and legacy_properties is not None:
                        requirement: dict[str, Any] = {
                            "kernels": sorted(entries),
                            "aspects": None,
                            "kernel_arguments": {
                                "target": target,
                                "format": "spirv-legacy",
                                "registered": False,
                                "arguments": read_kernel_arguments(payload),
                            },
                        }
                        if (modes := read_spirv_execution_modes(payload)) is not None:
                            requirement["kernel_execution_modes"] = modes
                        legacy_properties.append(requirement)
    return images, framed, kernels if complete else None


def _enrich_legacy_properties(
    registered: list[dict[str, Any]], legacy: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Join an old registration row to a single image with the same kernels."""
    image_by_names: dict[frozenset[str], dict[str, Any] | None] = {}
    for raw_image in legacy:
        names = frozenset(raw_image["kernels"])
        image_by_names[names] = None if names in image_by_names else raw_image
    registration_count = Counter(frozenset(row["kernels"]) for row in registered)
    for row in registered:
        if "kernel_arguments" in row:
            continue
        names = frozenset(row["kernels"])
        image = image_by_names.get(names)
        if image is None or registration_count[names] != 1:
            continue
        row["kernel_arguments"] = {**image["kernel_arguments"], "registered": True}
        if "kernel_execution_modes" in image:
            row["kernel_execution_modes"] = image["kernel_execution_modes"]
    return registered


def attach_sycl_evidence(elf: ELFFile, metadata: ElfMetadata) -> None:
    """Keep executable entry points distinct from host launch properties."""
    from .sycl_hcf import read_hcf
    from .sycl_properties import read_sycl_kernel_requirements

    properties = read_sycl_kernel_requirements(elf)
    legacy_properties: list[dict[str, Any]] = []
    global_linkage: list[dict[str, Any]] = []
    images, framed, kernels = _inventory(
        elf, legacy_properties=legacy_properties, global_linkage=global_linkage
    )
    if legacy_properties and kernels is not None:
        properties = (
            _enrich_legacy_properties(properties, legacy_properties)
            if properties
            else legacy_properties
        )
    hcf_images, hcf_properties = read_hcf(elf)
    if hcf_images:
        images += hcf_images
        properties = (properties or []) + hcf_properties
        kernels = None  # the SPIR-V inventory excludes HCF code objects
    metadata.sycl_images = images
    metadata.sycl_global_linkage = global_linkage or None
    metadata.sycl_kernel_requirements = properties
    if framed:
        metadata.sycl_entry_points = {
            "kernels": None if kernels is None else sorted(kernels)
        }
    elif properties is not None:
        metadata.sycl_entry_points = {}
