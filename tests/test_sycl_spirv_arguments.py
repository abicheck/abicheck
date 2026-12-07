"""Device kernel signatures from SPIR-V, including absent evidence."""

from __future__ import annotations

import struct

import pytest

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_properties import _kernel_defaults, _LocalDefault
from abicheck.extract.sycl_spirv_arguments import read_kernel_arguments
from abicheck.extract.sycl_spirv_specialization import read_specialization_uses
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


def _specialization_module(
    *, order="<", swap=False, unresolved=False, composite=False, ext_set="", ext_op=12
) -> bytes:
    def inst(op, *operands):
        return (((len(operands) + 1) << 16) | op, *operands)

    first, second = (1, 0) if swap else (0, 1)
    name = ext_set.encode("ascii") + b"\0"
    import_words = [
        int.from_bytes(name[i : i + 4], "little") for i in range(0, len(name), 4)
    ]
    words = (
        0x07230203,
        0x00010000,
        0,
        36,
        0,
        *(inst(11, 30, *import_words) if ext_set else ()),
        *inst(14, 2, 2),
        *inst(15, 6, 10, ord("K")),
        *inst(15, 6, 20, ord("J")),
        *inst(71, 5, 1, first),
        *inst(71, 6, 1, second),
        *inst(19, 1),
        *inst(21, 2, 32, 0),
        *inst(32, 3, 5, 2),
        *inst(33, 4, 1, 3),
        *inst(50, 2, 5, 1),
        *inst(50, 2, 6, 7),
        *(inst(51, 7, 27, 5, 6) + inst(51, 8, 28, 27) if composite else ()),
        *inst(54, 1, 10, 0, 4),
        *inst(55, 3, 11),
        *inst(248, 12),
        *inst(57, 1, 13, 24, 11),
        *inst(253),
        *inst(56),
        *inst(54, 1, 20, 0, 4),
        *inst(55, 3, 21),
        *inst(248, 22),
        *(inst(5911, 32) + inst(5912, 33, 32) + inst(5913, 34, 33) if ext_set else ()),
        *(inst(ext_op, 2, 31, 30, 1, 5) if ext_set else ()),
        *inst(62, 21, 6),
        *(inst(128, 2, 23, 5, 6) if unresolved else ()),  # OpIAdd uses both IDs
        *inst(253),
        *inst(56),
        *inst(54, 1, 24, 0, 4),
        *inst(55, 3, 25),
        *inst(248, 26),
        *inst(62, 25, 28 if composite else 5),
        *inst(253),
        *inst(56),
    )
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("swap", [False, True])
def test_scalar_specialization_uses_follow_the_entry_and_its_calls(order, swap):
    assert read_specialization_uses(
        _specialization_module(order=order, swap=swap), {0, 1}
    ) == {
        "K": {int(swap)},
        "J": {int(not swap)},
    }


def test_unhandled_specialization_operand_and_missing_decorations_stay_unknown():
    data = _specialization_module(unresolved=True)
    assert read_specialization_uses(data, {0, 1}) == {"K": {0}, "J": None}
    assert read_specialization_uses(data, {0, 2}) is None
    assert read_specialization_uses(data[:-3], {0, 1}) is None


@pytest.mark.parametrize(
    ("ext_set", "ext_op", "known"),
    [
        ("NonSemantic.Shader.DebugInfo.200", 12, {1}),
        ("NonSemantic.Shader.DebugInfo.200", 4433, {1}),
        ("Vendor.Unknown", 12, None),
    ],
)
def test_metadata_references_preserve_specialization_uses(ext_set, ext_op, known):
    data = _specialization_module(ext_set=ext_set, ext_op=ext_op)
    assert read_specialization_uses(data, {0, 1}) == {"K": {0}, "J": known}


def test_nested_specialization_composite_needs_every_leaf_for_a_default():
    data = _specialization_module(composite=True)
    assert read_specialization_uses(data, {0, 1}) == {"K": {0, 1}, "J": {1}}
    default = _LocalDefault("local", "0100000007000000", frozenset({0, 1}))
    assert _kernel_defaults(data, {"K", "J"}, {0: default, 1: default}) == {
        "K": {"local": "0100000007000000"}
    }


def test_stored_kernel_defaults_require_matching_unambiguous_evidence(tmp_path):
    def saved(side, value=None, *, duplicate=False):
        binary = AbiSnapshot(library="lib.so", version=side)
        row = {
            **_row({KERNEL: []}),
            "registered_kernel_count": [1],
            "spec_constant_count": [2],
            "spec_defaults": {"s": None},
        }
        if value is not None:
            row["kernel_spec_defaults"] = {KERNEL: {"s": value}}
        binary.elf = _metadata(row, row) if duplicate else _metadata(row)
        path = tmp_path / f"{side}.json"
        save_snapshot(binary, path)
        evidence = load_snapshot(path).elf
        assert evidence is not None
        return evidence

    old = saved("old", "01000000")
    new = saved("new", "05000000")
    assert [
        (c.kind.value, c.field_name, c.new_value)
        for c in compare_sycl_kernels(old, new)
    ] == [
        ("sycl_spec_constant_default_changed", f"{KERNEL} on spir64", "0x05000000"),
    ]
    assert compare_sycl_kernels(old, saved("missing")) == []
    assert (
        compare_sycl_kernels(old, saved("duplicate", "05000000", duplicate=True)) == []
    )
