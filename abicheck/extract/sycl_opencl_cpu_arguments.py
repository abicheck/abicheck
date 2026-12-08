# SPDX-License-Identifier: Apache-2.0
"""Read argument widths from Intel OpenCL CPU AOT executable metadata.

The layout was checked against the 2026.2 CPU runtime's serializers and
executables built with opencl-aot. Read only the executable format and
metadata version tested there. The OpenCL loader uses .ocl.meta to validate
argument sizes.
"""

from __future__ import annotations

import struct
from io import BytesIO

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .sycl_image_payload import MAX_IMAGE_BYTES, read_elf_image_section

_ELF64_LE = b"\x7fELF\x02\x01"
_EXECUTABLE = (0xFF04, 62)  # Intel OpenCL executable type and EM_X86_64.
_CONTAINER_VERSION = struct.pack("<I", 23)
_METADATA_VERSION = (1, 32)
_MAX_SECTIONS = 16
_MAX_METADATA = 2 << 20
_MAX_ENTRIES = 1 << 14
_MAX_STRING = 1 << 16

# KernelProperties surrounds its counted attribute string with fixed fields.
_PROPERTIES_PREFIX = 134
_PROPERTIES_SUFFIX = 31
_EMPTY_PROGRAM_METADATA = bytes(20)

_POINTER_ADDRESS_SPACES = {9: "global", 10: "constant"}
# Observed with OpenCL C and DPC++ images compiled by the Intel CPU runtime.
# These descriptors carry the image kind and handle width. The three access
# modes of an image2d_t all emit the same kind.
_RESOURCE_KINDS = {
    11: "image2d_t",
    13: "image3d_t",
    14: "image2d_array_t",
    16: "image1d_t",
    17: "image1d_array_t",
    18: "image1d_buffer_t",
    21: "sampler_t",
}
_BY_VALUE_KINDS = {0, 7}  # Scalar and aggregate kernel arguments.


def is_opencl_cpu_header(data: bytes) -> bool:
    return (
        len(data) >= 20
        and data.startswith(_ELF64_LE)
        and struct.unpack_from("<HH", data, 16) == _EXECUTABLE
    )


def read_opencl_cpu_arguments(data: bytes) -> dict[str, list[str] | None] | None:
    """Return the explicit ABI shapes, or None for unsupported metadata."""
    if len(data) > MAX_IMAGE_BYTES or not is_opencl_cpu_header(data):
        return None
    try:
        elf = ELFFile(BytesIO(data))
        if not 0 < elf.num_sections() <= _MAX_SECTIONS:
            return None
        version = read_elf_image_section(elf, data, ".ocl.ver", "SHT_NULL", 4)
        if version != _CONTAINER_VERSION:
            return None
        meta = read_elf_image_section(elf, data, ".ocl.meta", "SHT_NULL", _MAX_METADATA)
        return _read_metadata(meta)
    except (ELFError, IndexError, ValueError, struct.error):
        return None


class _MetadataReader:
    def __init__(self, data: bytes) -> None:
        self.stream = BytesIO(data)

    def take(self, size: int) -> bytes:
        field = self.stream.read(size)
        if len(field) != size:
            raise ValueError("truncated CPU AOT metadata")
        return field

    def count(self) -> int:
        size = int.from_bytes(self.take(4), "little")
        if size > _MAX_ENTRIES:
            raise ValueError("CPU AOT metadata entry count exceeds limit")
        return size

    def string(self) -> str:
        size = int.from_bytes(self.take(4), "little")
        if size > _MAX_STRING:
            raise ValueError("CPU AOT metadata string exceeds limit")
        if not size:
            return ""
        text = self.take(size)
        if text[-1] != 0 or b"\0" in text[:-1]:
            raise ValueError("invalid CPU AOT metadata string")
        return text[:-1].decode("utf-8")

    def expect(self, value: bytes) -> None:
        if self.take(len(value)) != value:
            raise ValueError("unsupported CPU AOT metadata record")


def _read_metadata(data: bytes) -> dict[str, list[str] | None] | None:
    reader = _MetadataReader(data)
    if struct.unpack("<2I", reader.take(8)) != _METADATA_VERSION:
        return None
    reader.string()  # Program name.
    reader.take(4)  # Program flags.
    shapes: dict[str, list[str] | None] = {}
    for _ in range(reader.count()):
        reader.expect(b"\0")  # CPU kernel class tag.
        name = reader.string()
        if not name or name in shapes:
            return None
        reader.take(8)  # Kernel flags and launch metadata.
        arguments = [_argument(reader.take(16)) for _ in range(reader.count())]
        supported = [argument for argument in arguments if argument is not None]
        shapes[name] = supported if len(supported) == len(arguments) else None
        _skip_kernel_properties(reader)
    reader.expect(_EMPTY_PROGRAM_METADATA)
    return None if reader.stream.read(1) else shapes


def _skip_kernel_properties(reader: _MetadataReader) -> None:
    reader.take(8)  # Argument buffer size and alignment, internal to the kernel.
    reader.take(4 * reader.count())  # Memory-object argument indexes.
    reader.expect(b"\0")  # CPU kernel properties class tag.
    reader.take(_PROPERTIES_PREFIX)
    reader.string()  # Kernel attributes.
    reader.take(_PROPERTIES_SUFFIX)
    for _ in range(reader.count()):
        reader.expect(bytes(3))  # CPU JIT container tags.
        reader.string()  # Native entry-point symbol.
        reader.expect(bytes(2))  # CPU JIT property tags.
        reader.take(5)  # JIT properties.


def _argument(data: bytes) -> str | None:
    kind, size, reserved, _buffer_offset = struct.unpack("<4I", data)
    if reserved or not size:
        return None
    if kind in _BY_VALUE_KINDS and size <= 0xFFFF:
        return f"byval:{size}B"
    if size == 8 and (address_space := _POINTER_ADDRESS_SPACES.get(kind)):
        return f"pointer<{address_space}>:{size}B"
    if size == 8 and (resource := _RESOURCE_KINDS.get(kind)):
        return f"{resource}:{size}B"
    return None
