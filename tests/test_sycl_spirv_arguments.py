"""Device kernel signatures from SPIR-V, including absent evidence."""

from __future__ import annotations

import struct

import pytest

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_spirv_arguments import read_kernel_arguments
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.snapshot import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot

KERNEL = "_ZTS1K"
KIND = "sycl_kernel_argument_abi_changed"


def _module(
    *,
    order: str = "<",
    bias: int = 0,
    width: int = 32,
    by_value: bool = False,
    opaque: bool = False,
) -> bytes:
    def instruction(opcode: int, *words: int) -> tuple[int, ...]:
        return ((len(words) + 1) << 16 | opcode, *words)

    result, argument, record, pointer, sig, function, parameter = range(
        bias + 1, bias + 8
    )
    name = struct.unpack("<2I", KERNEL.encode() + b"\0\0")
    decoration = instruction(71, parameter, 38, 2) if by_value else ()
    argument_type = pointer if by_value else argument
    typ = (
        instruction(27, argument, 100)
        if opaque
        else instruction(21, argument, width, 0)
    )
    words = [
        0x07230203,
        0x00010000,
        0,
        bias + 9,
        0,
        *instruction(14, 2, 2),  # Physical64 / OpenCL
        *instruction(15, 6, function, *name),
        *decoration,
        *instruction(19, result),
        *typ,
        *instruction(30, record, argument),
        *instruction(32, pointer, 7, record),
        *instruction(33, sig, result, argument_type),
        *instruction(54, result, function, 0, sig),
        *instruction(55, argument_type, parameter),
        *instruction(248, bias + 8),  # OpLabel
        *instruction(253),  # OpReturn
        *instruction(56),
    ]
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("by_value", "expected"), [(False, "i32"), (True, "byval({i32})")]
)
def test_kernel_shapes_ignore_ids_and_module_byte_order(order, by_value, expected):
    assert read_kernel_arguments(_module(order=order, bias=100, by_value=by_value)) == {
        KERNEL: [expected],
    }


def test_unknown_argument_is_preserved_in_the_inventory():
    assert read_kernel_arguments(_module(opaque=True)) == {KERNEL: None}
    assert read_kernel_arguments(_module()[:-2]) is None
    assert read_kernel_arguments(_module()[:-4] + b"\0" * 4) is None
    assert read_kernel_arguments(_module()[:-4]) == {KERNEL: None}


def _row(arguments, *, target="spir64"):
    return {
        "kernels": [KERNEL],
        "kernel_arguments": {"target": target, "arguments": arguments},
    }


def _metadata(*rows):
    return ElfMetadata(sycl_kernel_requirements=list(rows))


@pytest.mark.parametrize(
    "new",
    [
        [_row({KERNEL: ["i64"]}, target="spir")],
        [_row({KERNEL: ["i64"]}), _row({KERNEL: ["i32"]})],
        [_row({KERNEL: ["i64"]}), _row({KERNEL: None})],
        [_row({KERNEL: ["i64"]}), _row(None)],
        [{"kernels": [KERNEL]}],
    ],
)
def test_ambiguous_different_target_or_older_evidence_does_not_compare(new):
    assert (
        compare_sycl_kernels(_metadata(_row({KERNEL: ["i32"]})), _metadata(*new)) == []
    )


def test_stored_kernel_argument_abi_remains_comparable(tmp_path):
    def saved(side, width):
        binary = AbiSnapshot(library="lib.so", version=side)
        binary.elf = _metadata(_row(read_kernel_arguments(_module(width=width))))
        path = tmp_path / f"{side}.json"
        save_snapshot(binary, path)
        return load_snapshot(path).elf

    old, new = saved("old", 32), saved("new", 64)
    assert old and new
    assert [
        (c.kind.value, c.symbol, c.field_name, c.old_value, c.new_value)
        for c in compare_sycl_kernels(old, new)
    ] == [(KIND, KERNEL, "spir64", "(i32)", "(i64)")]
