"""CUDA fatbinary bounds and cubin argument evidence."""

from __future__ import annotations

import struct

import pytest

from abicheck.extract.sycl_cuda_arguments import read_cuda_arguments


def _param(ordinal: int, offset: int, width: int) -> bytes:
    return struct.pack("<BBHIHHI", 4, 0x17, 12, 0, ordinal, offset, width << 18)


def _bank(size: int) -> bytes:
    return struct.pack("<BBH", 3, 0x19, size)


def _fatbinary(info: bytes, *, kind: int = 2, sm: int = 90, features: int = 1) -> bytes:
    """Single CUDA 13 frame and a minimal ELF with its named info section."""
    names = b"\0.shstrtab\0.nv.info.kernel\0"
    ident = b"\x7fELF\x02\x01\x01\x41\x08".ljust(16, b"\0")
    elf = struct.pack(
        "<16sHHIQQQIHHHHHH", ident, 2, 190, 1, 0, 0, 64, sm << 8, 64, 0, 0, 64, 3, 1
    )
    payload = 64 * 4
    elf += bytes(64)
    elf += struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, payload, len(names), 0, 0, 1, 0)
    elf += struct.pack(
        "<IIQQQQIIQQ", 11, 0x70000000, 0, 0, payload + len(names), len(info), 0, 0, 1, 0
    )
    elf += names + info
    record = bytearray(64)
    struct.pack_into("<HHIQ", record, 0, kind, 0x101, len(record), len(elf))
    struct.pack_into("<I", record, 28, sm)
    struct.pack_into("<I", record, 40, features << 20)
    return (
        struct.pack("<IHHQ", 0xBA55ED50, 1, 16, len(record) + len(elf)) + record + elf
    )


@pytest.mark.parametrize(("features", "suffix"), [(0, ""), (1, "a"), (2, "f")])
def test_cuda_feature_suffix_and_layout_from_ordinal_order(features, suffix):
    data = _fatbinary(_param(1, 8, 4) + _bank(12) + _param(0, 0, 8), features=features)
    target = f"nvptx64@sm_90{suffix}"
    assert read_cuda_arguments(data, include_layout=False) == (target, None)
    assert read_cuda_arguments(data) == (target, {"kernel": ["8B@0", "4B@8"]})


@pytest.mark.parametrize(
    "info",
    [
        _param(0, 0, 8),  # no observed parameter bank
        _bank(16) + _param(0, 0, 8),  # missing tail
        _bank(8) + _param(0, 0, 8) + _param(0, 0, 8),  # duplicate ordinal
        _bank(8) + _param(1, 0, 8),  # missing ordinal
        _bank(12) + _param(0, 0, 8) + _param(1, 4, 8),  # overlapping arguments
        _bank(8) + _param(0, 0, 8)[:-1],  # truncated parameter descriptor
        _bank(0) + _param(0, 0, 0),  # zero argument size
    ],
)
def test_incomplete_parameter_evidence_preserves_the_cuda_target(info):
    assert read_cuda_arguments(_fatbinary(info)) == ("nvptx64@sm_90a", {"kernel": None})


def test_unread_fatbinary_cannot_establish_a_native_target():
    data = _fatbinary(_bank(0))
    assert read_cuda_arguments(data) == ("nvptx64@sm_90a", {"kernel": []})
    mismatched_architecture = bytearray(data)
    struct.pack_into("<I", mismatched_architecture, 16 + 28, 80)
    for unread in (
        data[:-1],
        data + data,
        _fatbinary(_bank(0), kind=1),
        _fatbinary(_bank(0), features=3),
        bytes(mismatched_architecture),
    ):
        assert read_cuda_arguments(unread) == ("", None)
