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


def read_sycl_images(elf: ELFFile) -> list[dict[str, str]]:
    images = []
    for section in elf.iter_sections():
        name = getattr(section, "name", "")
        candidate = bool(
            _TARGET.fullmatch(name)
            or name.startswith(_PREFIX)
            or name == ".llvm.offloading"
        )
        size = section["sh_size"]
        fmt, target = "unknown", ""
        if (
            section["sh_type"] == "SHT_PROGBITS"
            and size >= 20
            and not section["sh_flags"] & 0x800
        ):
            elf.stream.seek(section["sh_offset"])
            header = elf.stream.read(20)
            if len(header) == 20 and candidate and (aot := _aot_target(header)):
                target, fmt = aot, "ELF"
            elif len(header) == 20:
                for order in ("<", ">"):
                    magic, version, _, bound, schema = struct.unpack(
                        order + "5I", header
                    )
                    if (
                        magic == 0x07230203
                        and version >> 16 == 1
                        and bound
                        and schema == 0
                        and size % 4 == 0
                    ):
                        target = _spirv_target(elf, size, order)
                        fmt = "SPIR-V"
                        break
        if candidate or target:
            images.append({"section": name, "target": target, "format": fmt})
    return images


def read_sycl(elf: ELFFile) -> tuple[list[dict[str, str]], list[dict[str, Any]] | None]:
    """The embedded image inventory and the images' kernel requirements."""
    from .sycl_properties import read_sycl_kernel_requirements

    return read_sycl_images(elf), read_sycl_kernel_requirements(elf)
