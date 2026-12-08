# SPDX-License-Identifier: Apache-2.0
"""Read DPC++ CUDA fatbinaries and their native kernel parameter layouts."""

from __future__ import annotations

import struct
from io import BytesIO
from typing import cast

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .sycl_image_payload import MAX_IMAGE_BYTES

CUDA_TARGET = "nvptx64"
_FATBIN_MAGIC = b"\x50\xed\x55\xba"
_FRAME = struct.Struct("<4sHHQ")
_RECORD = struct.Struct("<HHIQ")
_ELF64_CUDA = b"\x7fELF\x02\x01\x01\x41"
_EM_CUDA = 190
_SHT_CUDA_INFO = 0x70000000
_INFO_PREFIX = ".nv.info."
_SVAL, _HVAL = 4, 3
_KPARAM_INFO, _CBANK_PARAM_SIZE = 0x17, 0x19
_MAX_SECTIONS = 8192
_MAX_INFO = 64 << 10


def is_cuda_fatbinary(data: bytes) -> bool:
    return data.startswith(_FATBIN_MAGIC)


def _native_image(data: bytes) -> tuple[str, bytes] | None:
    """Read one driver image, with one cubin and optional same-target PTX."""
    if not _FRAME.size <= len(data) <= MAX_IMAGE_BYTES:
        return None
    magic, version, start, size = _FRAME.unpack_from(data)
    if (magic, version, start, size) != (
        _FATBIN_MAGIC,
        1,
        _FRAME.size,
        len(data) - _FRAME.size,
    ):
        return None
    architecture: tuple[int, int] | None = None
    native = b""
    while start < len(data):
        if start + 64 > len(data):
            return None
        kind, revision, header, size = _RECORD.unpack_from(data, start)
        payload = start + header
        end = payload + size
        if (
            kind not in (1, 2)
            or revision != 0x101
            or header < 64
            or not size
            or end > len(data)
        ):
            return None
        sm = struct.unpack_from("<I", data, start + 28)[0]
        flags = struct.unpack_from("<I", data, start + 40)[0]
        # The fatbinary record keeps feature suffixes that some cubin ELF
        # headers do not distinguish, such as sm_100a and sm_100f.
        features = (flags >> 20) & 3
        identity = sm, features
        if not 0 < sm < 256 or features == 3 or architecture not in (None, identity):
            return None
        architecture = identity
        if kind == 2:
            if native:
                return None
            native = data[payload:end]
        start = end
    if architecture is None or len(native) < 64 or not native.startswith(_ELF64_CUDA):
        return None
    sm, features = architecture
    elf_type, machine = struct.unpack_from("<HH", native, 16)
    sections = struct.unpack_from("<Q", native, 40)[0]
    flags = struct.unpack_from("<I", native, 48)[0]
    section_size, count, names = struct.unpack_from("<HHH", native, 58)
    if (
        elf_type != 2  # ET_EXEC
        or machine != _EM_CUDA
        or (flags >> 8) & 0xFF != sm
        or section_size != 64
        or not 0 < names < count <= _MAX_SECTIONS
        or not 64 <= sections <= len(native) - section_size * count
    ):
        return None
    return f"{CUDA_TARGET}@sm_{sm}{('', 'a', 'f')[features]}", native


def _kernel_shape(data: bytes) -> list[str] | None:
    sizes: dict[int, tuple[int, int]] = {}
    bank_size: int | None = None
    offset = 0
    while offset + 4 <= len(data):
        encoding, attribute, value = struct.unpack_from("<BBH", data, offset)
        offset += 4
        if encoding not in (1, 2, _HVAL, _SVAL):
            return None
        if attribute == _CBANK_PARAM_SIZE:
            if encoding != _HVAL or bank_size is not None:
                return None
            bank_size = value
        if attribute == _KPARAM_INFO:
            if encoding != _SVAL or value != 12 or offset + value > len(data):
                return None
            _, ordinal, start, flags = struct.unpack_from("<IHHI", data, offset)
            width = flags >> 18  # EIATTR_KPARAM_INFO Size, in bytes.
            if not width or ordinal in sizes:
                return None
            sizes[ordinal] = start, width
        if encoding == _SVAL:
            offset += value
    if offset != len(data) or bank_size is None:
        return None
    return _parameter_bank_shape(sizes, bank_size)


def _parameter_bank_shape(
    sizes: dict[int, tuple[int, int]], bank_size: int
) -> list[str] | None:
    end = 0
    shape = []
    for ordinal in range(len(sizes)):
        if ordinal not in sizes:
            return None
        start, width = sizes[ordinal]
        if start < end:
            return None
        end = start + width
        shape.append(f"{width}B@{start}")
    return shape if end == bank_size else None


def read_cuda_arguments(
    data: bytes, *, include_layout: bool = True
) -> tuple[str, dict[str, list[str] | None] | None]:
    """Return the native architecture and any validated cubin parameter layouts."""
    image = _native_image(data)
    if image is None:
        return "", None
    target, native = image
    if not include_layout:
        return target, None
    try:
        elf = ELFFile(BytesIO(native))
        if not 0 < elf.num_sections() <= _MAX_SECTIONS:
            return target, None
        shapes: dict[str, list[str] | None] = {}
        for section in elf.iter_sections():
            name = section.name
            if not name.startswith(_INFO_PREFIX):
                continue
            kernel = name[len(_INFO_PREFIX) :]
            start, size = section["sh_offset"], section["sh_size"]
            section_type = cast(
                "int | str", section["sh_type"]
            )  # Vendor types stay numeric.
            if (
                kernel in shapes
                or section_type != _SHT_CUDA_INFO
                or section.compressed
                or not 0 < size <= _MAX_INFO
                or not 0 <= start <= len(native) - size
            ):
                shapes[kernel] = None
                continue
            shapes[kernel] = _kernel_shape(native[start : start + size])
    except (ELFError, IndexError, ValueError, struct.error):
        return target, None
    return target, shapes
