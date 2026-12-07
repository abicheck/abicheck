# SPDX-License-Identifier: Apache-2.0
"""Decode one bounded DPC++ device image payload."""

from __future__ import annotations

import zstandard
from elftools.elf.elffile import ELFFile

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
MAX_IMAGE_BYTES = 64 << 20


def read_elf_image_section(
    elf: ELFFile, data: bytes, name: str, section_type: str | int, limit: int
) -> bytes:
    """Read a unique bounded section, including native sections marked SHT_NULL."""
    sections = [section for section in elf.iter_sections() if section.name == name]
    if len(sections) != 1:
        return b""
    section = sections[0]
    start, size = section["sh_offset"], section["sh_size"]
    if (
        section["sh_type"] != section_type
        or section.compressed
        or not 0 < size <= limit
        or not 0 <= start <= len(data) - size
    ):
        return b""
    return data[start : start + size]


def decompress_sycl_payload(frame: bytes) -> bytes | None:
    try:
        params = zstandard.get_frame_parameters(frame)
        if params.window_size > MAX_IMAGE_BYTES:
            return None
        if (
            params.content_size != zstandard.CONTENTSIZE_UNKNOWN
            and params.content_size > MAX_IMAGE_BYTES
        ):
            return None
        return zstandard.ZstdDecompressor().decompress(
            frame, max_output_size=MAX_IMAGE_BYTES, allow_extra_data=False
        )
    except zstandard.ZstdError:
        return None
