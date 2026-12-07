# SPDX-License-Identifier: Apache-2.0
"""Recognize the LLVM OffloadBinary container used by the SYCL driver."""

from __future__ import annotations

import re
import struct
from typing import NamedTuple

_TARGET = re.compile(r"(?:spir(?:v)?(?:32|64)?|nvptx64|amdgcn)(?:[-_][\w.-]+)?")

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


class OffloadImage(NamedTuple):
    metadata: dict[str, str]
    payload: bytes | None


def _offload_entry(blob: bytes, version: int, e: int) -> OffloadImage | None:
    """One entry as an image; ``None`` for another producer's (OpenMP, CUDA, HIP)."""
    kind, producer, _flags, strings, nstrings, image, size = struct.unpack_from(
        "<HHIQQQQ", blob, e
    )
    if _is_other(version, producer) and not _is_sycl(version, producer):
        return None
    triple = _offload_strings(blob, version, strings, nstrings).get("triple", "")
    target = triple.split("-", 1)[0]
    return OffloadImage(
        {
            "section": ".llvm.offloading",
            "target": target if _TARGET.fullmatch(target) else "",
            "format": _OFFLOAD_KIND.get(kind, "unknown"),
        },
        blob[image : image + size]
        if size and e + 40 <= image <= len(blob) - size
        else None,
    )


def read_offload_images(data: bytes) -> list[OffloadImage]:
    """The target and bounded payload for each SYCL image in an OffloadBinary.

    Entries another offload producer (OpenMP, CUDA, HIP) wrote are not SYCL
    images and are skipped. When parsing stops before the section's end (an
    unsupported or truncated binary, a truncated entry table, the entry
    limit), one image with no target is added (coverage unknown) beside what
    was read, never a guessed target.
    """
    images: list[OffloadImage] = []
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
    return [*images, OffloadImage(dict(_UNKNOWN_OFFLOAD), None)]


def read_offload_binaries(data: bytes) -> list[dict[str, str]]:
    """Project the image targets and formats, including unread entries."""
    return [image.metadata for image in read_offload_images(data)]
