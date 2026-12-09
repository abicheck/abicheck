# SPDX-License-Identifier: Apache-2.0
"""Inspect explicit producer stamps in a device image's own metadata."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from io import BytesIO

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from ..model.sycl_aspect_layout import AspectLayout, producer_aspect_layout
from .sycl_image_payload import read_elf_image_section
from .sycl_spirv_arguments import _FUNCTION, _instructions, _spirv_order, _spirv_string

_MODULE_PROCESSED = 330
_MAX_STAMP_BYTES = 1 << 16
_MAX_ELF_SECTIONS = 8192


def _spirv_stamps(data: bytes, order: str) -> Iterator[str]:
    for op, begin, end in _instructions(data, order):
        if op == _FUNCTION:
            break
        if op == _MODULE_PROCESSED and end - begin <= _MAX_STAMP_BYTES:
            yield _spirv_string(data[begin:end], order)


def image_aspect_layout(payload: bytes) -> tuple[bool, AspectLayout | None]:
    """Read producer metadata when the image supplies it."""
    try:
        if (order := _spirv_order(payload)) is not None:
            return producer_aspect_layout(_spirv_stamps(payload, order))
        if payload.startswith(b"\x7fELF"):
            elf = ELFFile(BytesIO(payload))
            if not 0 < elf.num_sections() <= _MAX_ELF_SECTIONS:
                return False, None
            comment = read_elf_image_section(
                elf,
                payload,
                ".comment",
                "SHT_PROGBITS",
                _MAX_STAMP_BYTES,
            )
            return producer_aspect_layout(
                comment.decode("ascii", "replace").split("\0")
            )
    except (ELFError, IndexError, ValueError, struct.error):
        return False, None
    return False, None
