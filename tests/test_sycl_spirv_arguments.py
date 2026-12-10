"""Device kernel signatures from SPIR-V, including absent evidence."""

from __future__ import annotations

import struct

import pytest

from abicheck.checker import compare
from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_properties import (
    _kernel_specializations,
    _LocalSpecialization,
    _SpecializationLayout,
)
from abicheck.extract.sycl_spirv_arguments import read_kernel_arguments
from abicheck.extract.sycl_spirv_specialization import read_specialization_uses
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.snapshot import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.run.sycl_images import spirv_scalar_argument

KERNEL = "_ZTS1K"
KIND = "sycl_kernel_argument_abi_changed"


def _module(
    *,
    order: str = "<",
    bias: int = 0,
    width: int = 32,
    by_value: bool = False,
    no_alias: bool = False,
    opaque: bool = False,
) -> bytes:
    def instruction(opcode: int, *words: int) -> tuple[int, ...]:
        return ((len(words) + 1) << 16 | opcode, *words)

    result, argument, record, pointer, sig, function, parameter = range(
        bias + 1, bias + 8
    )
    name = struct.unpack("<2I", KERNEL.encode() + b"\0\0")
    decoration = instruction(71, parameter, 38, 2) if by_value else ()
    if no_alias:
        decoration += instruction(71, parameter, 38, 4)
    argument_type = pointer if by_value or no_alias else argument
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


@pytest.mark.parametrize("order", ["<", ">"])
def test_kernel_boolean_argument_is_distinct_from_integer(order):
    boolean = read_kernel_arguments(spirv_scalar_argument(None, order, KERNEL))
    integer = read_kernel_arguments(spirv_scalar_argument(32, order, KERNEL))
    assert boolean == {KERNEL: ["bool"]}
    assert integer == {KERNEL: ["i32"]}
    (change,) = compare_sycl_kernels(_metadata(_row(boolean)), _metadata(_row(integer)))
    assert change.kind.value == KIND


def test_no_alias_decoration_preserves_the_by_value_argument_layout():
    old = read_kernel_arguments(_module(by_value=True, no_alias=True))
    new = read_kernel_arguments(_module(by_value=True, no_alias=True, width=64))
    assert old == {KERNEL: ["byval({i32})"]}
    assert new == {KERNEL: ["byval({i64})"]}
    assert read_kernel_arguments(_module(no_alias=True)) == {KERNEL: ["ptr64[7]"]}
    (change,) = compare_sycl_kernels(_metadata(_row(old)), _metadata(_row(new)))
    assert change.kind.value == KIND
    assert change.symbol == KERNEL


def _resource_argument_module(order, image_operands, sampler_operands=()):
    def instruction(opcode, *args):
        return (((len(args) + 1) << 16) | opcode, *args)

    name = struct.unpack("<2I", KERNEL.encode() + b"\0\0")
    words = (
        0x07230203,
        0x00010000,
        0,
        10,
        0,
        *instruction(14, 2, 2),
        *instruction(15, 6, 5, *name),
        *instruction(19, 1),
        *instruction(25, 2, 1, *image_operands),
        *instruction(26, 3, *sampler_operands),
        *instruction(33, 4, 1, 2, 3),
        *instruction(54, 1, 5, 0, 4),
        *instruction(55, 2, 6),
        *instruction(55, 3, 7),
        *instruction(248, 8),
        *instruction(253),
        *instruction(56),
    )
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("dimension", "arrayed", "access", "expected"),
    [
        (0, 0, 0, "image1d_t[read_only]"),
        (0, 1, 1, "image1d_array_t[write_only]"),
        (1, 0, 0, "image2d_t[read_only]"),
        (1, 1, 2, "image2d_array_t[read_write]"),
        (2, 0, 0, "image3d_t[read_only]"),
        (5, 0, 1, "image1d_buffer_t[write_only]"),
    ],
)
def test_opencl_image_dimensions_access_and_sampler(
    order, dimension, arrayed, access, expected
):
    data = _resource_argument_module(order, (dimension, 0, arrayed, 0, 0, 0, access))
    assert read_kernel_arguments(data) == {KERNEL: [expected, "sampler_t"]}


@pytest.mark.parametrize(
    ("image_operands", "sampler_operands"),
    [
        ((1, 0, 0, 0, 0, 0), ()),  # Missing access qualifier.
        ((1, 0, 0, 0, 0, 0, 3), ()),  # Unknown qualifier.
        ((1, 1, 0, 0, 0, 0, 0), ()),  # Depth image.
        ((1, 0, 0, 1, 0, 0, 0), ()),  # Multisampled image.
        ((2, 0, 1, 0, 0, 0, 0), ()),  # 3D array.
        ((1, 0, 0, 0, 0, 1, 0), ()),  # Explicit format.
        ((1, 0, 0, 0, 0, 0, 0), (1,)),  # Malformed sampler.
    ],
)
def test_other_image_and_sampler_arguments_remain_unknown(
    image_operands, sampler_operands
):
    data = _resource_argument_module("<", image_operands, sampler_operands)
    assert read_kernel_arguments(data) == {KERNEL: None}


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


@pytest.mark.parametrize("image_unreadable", [False, True], ids=["signature", "image"])
def test_unread_kernel_signature_is_reported_alongside_a_readable_target_edit(
    tmp_path, image_unreadable
):
    def saved(side, spirv, aot):
        snapshot = AbiSnapshot(
            library="lib.so",
            version=side,
            elf=_metadata(_row(spirv), _row(aot, target="spir64_x86_64")),
        )
        path = tmp_path / f"{side}.json"
        save_snapshot(snapshot, path)
        return load_snapshot(path)

    original = read_kernel_arguments(_module())
    old = saved("old", original, original)
    new = saved(
        "new",
        None if image_unreadable else read_kernel_arguments(_module(opaque=True)),
        read_kernel_arguments(_module(width=64)),
    )
    result = compare(old, new)
    assert [
        (change.symbol, change.field_name, change.old_value, change.new_value)
        for change in result.changes
        if change.kind.value == KIND
    ] == [(KERNEL, "spir64_x86_64", "(i32)", "(i64)")]
    assert (
        f"SYCL kernel argument signatures unavailable on the new side (spir64: {KERNEL})"
        in result.coverage_warnings
    )


def _specialization_module(
    *,
    order="<",
    swap=False,
    operation=(),
    composite=False,
    ext_set="",
    ext_op=12,
    projection=(),
    global_projection=False,
) -> bytes:
    def inst(op, *operands):
        return (((len(operands) + 1) << 16) | op, *operands)

    first, second = (1, 0) if swap else (0, 1)
    name = ext_set.encode("ascii") + b"\0"
    import_words = [
        int.from_bytes(name[i : i + 4], "little") for i in range(0, len(name), 4)
    ]
    whole = composite and not projection
    pointer, signature = (29, 9) if whole else (3, 4)
    words = (
        0x07230203,
        0x00010000,
        0,
        38,
        0,
        *(inst(11, 30, *import_words) if ext_set else ()),
        *inst(14, 2, 2),
        *inst(15, 6, 10, ord("K")),
        *inst(15, 6, 20, ord("J")),
        *inst(71, 5, 1, first),
        *inst(71, 6, 1, second),
        *inst(19, 1),
        *inst(21, 2, 32, 0),
        *inst(20, 36),  # OpTypeBool
        *inst(32, 3, 5, 2),
        *inst(33, 4, 1, 3),
        *(inst(30, 7, 2, 2) + inst(30, 8, 7) if composite else ()),
        *(inst(32, 29, 5, 8) + inst(33, 9, 1, 29) if whole else ()),
        *inst(41, 36, 37),  # OpConstantTrue
        *inst(50, 2, 5, 1),
        *inst(50, 2, 6, 7),
        *(inst(51, 7, 27, 5, 6) + inst(51, 8, 28, 27) if composite else ()),
        *(inst(52, 2, 35, 81, 28, *projection) if global_projection else ()),
        *inst(54, 1, 10, 0, signature),
        *inst(55, pointer, 11),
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
        *(inst(operation[0], 2, 23, *operation[1:]) if operation else ()),
        *inst(253),
        *inst(56),
        *inst(54, 1, 24, 0, signature),
        *inst(55, pointer, 25),
        *inst(248, 26),
        *(
            inst(81, 2, 35, 28, *projection)
            if projection and not global_projection
            else ()
        ),
        *inst(62, 25, 35 if projection else (28 if composite else 5)),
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


@pytest.mark.parametrize("operation", [(126, 5), (128, 5, 6), (199, 6, 5), (200, 5)])
def test_numeric_operands_scope_specialization_uses(operation):
    data = _specialization_module(operation=operation)
    assert read_specialization_uses(data, {0, 1}) == {"K": {0}, "J": {0, 1}}


def test_unhandled_specialization_operand_and_missing_decorations_stay_unknown():
    data = _specialization_module(operation=(169, 37, 5, 6))  # OpSelect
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


@pytest.mark.parametrize(
    ("projection", "leaves"),
    [((), {0, 1}), ((0, 0), {0}), ((0, 1), {1}), ((1, 0), None), ((0, 5), None)],
)
def test_nested_specialization_composite_needs_every_leaf_for_a_default(
    projection, leaves
):
    data = _specialization_module(composite=True, projection=projection)
    assert read_specialization_uses(data, {0, 1}) == {"K": leaves, "J": {1}}
    item = _LocalSpecialization(
        "local", _SpecializationLayout(((0, 0, 4), (1, 4, 4)), 8), "0100000007000000"
    )
    sizes, defaults, members = _kernel_specializations(
        data, {"K", "J"}, {0: item, 1: item}
    )
    assert sizes == {name: {"local": 8} for name in ("K", "J") if name == "J" or leaves}
    assert defaults == ({"K": {"local": "0100000007000000"}} if not projection else {})
    first = {"offset": 0, "value": "01000000"}
    second = {"offset": 4, "value": "07000000"}
    expected = {"J": {"local": [second]}}
    if leaves:
        expected["K"] = {
            "local": [member for i, member in enumerate((first, second)) if i in leaves]
        }
    assert members == expected


@pytest.mark.parametrize(
    ("projection", "expected"),
    [((0, 0), {"K": {0}, "J": {1}}), ((0, 1), {"K": {1}, "J": {1}}), ((0, 5), None)],
)
def test_module_scope_specialization_projection_follows_the_selected_leaf(
    projection, expected
):
    data = _specialization_module(
        composite=True, projection=projection, global_projection=True
    )
    assert read_specialization_uses(data, {0, 1}) == expected


def _runtime_vector_extract_module(
    index_kind: str, order: str, *, merge: bool = False, ordinary: bool = False
) -> bytes:
    def inst(op, *operands):
        return (((len(operands) + 1) << 16) | op, *operands)

    indices = {
        "parameter": (),
        "whole": (),
        "literal": inst(43, 10, 24, 1, 0),
        "null": inst(46, 2, 24),
        "literal_projection": (
            inst(43, 2, 26, 0)
            + inst(43, 2, 28, 1)
            + inst(44, 6, 27, 26, 28)
            + inst(52, 2, 24, 81, 27, 1)
        ),
        "outside": inst(43, 10, 24, 0, 1),
        "specialization": inst(50, 2, 24, 0),
    }
    vector = ()
    if ordinary:
        vector = inst(43, 2, 40, 3) + inst(43, 2, 41, 5) + inst(44, 6, 42, 40, 41)
    elif merge:
        vector = inst(50, 2, 40, 3) + inst(50, 2, 41, 5) + inst(51, 6, 42, 40, 41)
    source = 38 if merge else (42 if ordinary else 17)
    use = (
        inst(62, 21, source)
        if index_kind == "whole"
        else inst(77, 2, 25, source, 22 if index_kind == "parameter" else 24)
        + inst(62, 21, 25)
    )
    words = (
        0x07230203,
        0x00010000,
        0,
        43 if merge or ordinary else 32,
        0,
        *inst(14, 2, 2),
        *inst(15, 6, 20, ord("K")),
        *inst(71, 4, 1, 0),
        *inst(71, 5, 1, 1),
        *(inst(71, 40, 1, 2) + inst(71, 41, 1, 3) if merge and not ordinary else ()),
        *(inst(71, 24, 1, 2) if index_kind == "specialization" else ()),
        *inst(19, 1),
        *inst(21, 2, 32, 0),
        *inst(21, 10, 64, 0),
        *inst(23, 6, 2, 2),
        *(inst(20, 31) + inst(43, 2, 29, 0) if merge else ()),
        *inst(30, 15, 6),
        *inst(32, 3, 5, 6 if index_kind == "whole" else 2),
        *inst(33, 8, 1, 3, 2),
        *inst(50, 2, 4, 1),
        *inst(50, 2, 5, 7),
        *inst(51, 6, 7, 4, 5),
        *vector,
        *inst(51, 15, 16, 7),
        *inst(52, 6, 17, 81, 16, 0),  # Projection of a composite member.
        *indices[index_kind],
        *inst(54, 1, 20, 0, 8),
        *inst(55, 3, 21),
        *inst(55, 2, 22),
        *inst(248, 23),
        *(
            inst(171, 31, 32, 22, 29)
            + inst(250, 32, 35, 36)
            + inst(248, 35)
            + inst(249, 37)
            + inst(248, 36)
            + inst(249, 37)
            + inst(248, 37)
            + inst(245, 6, 38, 7, 35, 42, 36)
            if merge
            else ()
        ),
        *use,
        *inst(253),
        *inst(56),
    )
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("index_kind", "leaves"),
    [
        ("parameter", {0, 1}),
        ("literal", {1}),
        ("null", {0}),
        ("literal_projection", {1}),
        ("outside", None),
        ("specialization", {0, 1, 2}),
    ],
)
def test_vector_extract_distinguishes_fixed_and_runtime_indices(
    index_kind, leaves, order
):
    data = _runtime_vector_extract_module(index_kind, order)
    spec_ids = {0, 1, 2} if index_kind == "specialization" else {0, 1}
    assert read_specialization_uses(data, spec_ids) == {"K": leaves}


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("index_kind", "leaves"),
    [
        ("literal", {1, 3}),
        ("parameter", {0, 1, 2, 3}),
        ("whole", {0, 1, 2, 3}),
        ("outside", None),
    ],
)
def test_merge_projects_each_possible_specialization_vector(index_kind, leaves, order):
    data = _runtime_vector_extract_module(index_kind, order, merge=True)
    assert read_specialization_uses(data, {0, 1, 2, 3}) == {"K": leaves}


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("merge", "index_kind", "leaves"),
    [(False, "parameter", set()), (True, "parameter", {0, 1}), (True, "literal", {1})],
)
def test_vector_uses_include_only_specialization_origins(
    merge, index_kind, leaves, order
):
    data = _runtime_vector_extract_module(index_kind, order, merge=merge, ordinary=True)
    assert read_specialization_uses(data, {0, 1}) == {"K": leaves}


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("operation", "literal", "reverse", "specialize_index", "leaves"),
    [
        (199, 0, False, False, {0}),
        (199, 1, False, False, {0, 1}),
        (199, 2, True, False, {0, 2}),
        (199, 2, False, True, {0, 2, 4}),
        (199, 4, False, False, {0, 1, 2, 3}),
        (199, None, False, False, {0, 1, 2, 3}),
        (137, 1, False, False, {0}),
        (137, 3, False, False, {0, 1, 2}),
        (137, 3, False, True, {0, 1, 2, 4}),
        (137, 3, True, False, {0, 1, 2, 3}),  # Literal dividend.
        (137, None, False, True, {0, 1, 2, 3, 4}),  # Runtime divisor.
        (137, 0, False, False, {0, 1, 2, 3}),  # Undefined remainder.
        (137, 5, False, False, {0, 1, 2, 3}),  # Bound outside the vector.
        (138, 3, False, False, {0, 1, 2, 3}),  # Signed remainder.
    ],
)
def test_vector_extract_uses_only_lanes_allowed_by_bounded_index(
    operation, literal, reverse, specialize_index, leaves, order
):
    def inst(op, *operands):
        return (((len(operands) + 1) << 16) | op, *operands)

    index = 16 if specialize_index else 22
    other = 23 if literal is None else 17
    operands = (other, index) if reverse else (index, other)
    words = (
        0x07230203,
        0x00010000,
        0,
        27,
        0,
        *inst(14, 2, 2),
        *inst(15, 6, 20, ord("K")),
        *inst(71, 10, 1, 0),
        *inst(71, 11, 1, 1),
        *inst(71, 12, 1, 2),
        *inst(71, 13, 1, 3),
        *(inst(71, 16, 1, 4) if specialize_index else ()),
        *inst(19, 1),
        *inst(21, 2, 32, 0),
        *inst(23, 3, 2, 4),
        *inst(32, 4, 5, 2),
        *inst(33, 5, 1, 4, 2, 2),
        *inst(50, 2, 10, 0),
        *inst(50, 2, 11, 1),
        *inst(50, 2, 12, 2),
        *inst(50, 2, 13, 3),
        *inst(51, 3, 14, 10, 11, 12, 13),
        *(inst(50, 2, 16, 0) if specialize_index else ()),
        *(inst(43, 2, 17, literal) if literal is not None else ()),
        *inst(54, 1, 20, 0, 5),
        *inst(55, 4, 21),
        *inst(55, 2, 22),
        *inst(55, 2, 23),
        *inst(248, 24),
        *inst(operation, 2, 25, *operands),
        *inst(77, 2, 26, 14, 25),
        *inst(62, 21, 26),
        *inst(253),
        *inst(56),
    )
    spec_ids = {0, 1, 2, 3, 4} if specialize_index else {0, 1, 2, 3}
    data = struct.pack(f"{order}{len(words)}I", *words)
    assert read_specialization_uses(data, spec_ids) == {"K": leaves}


def _locally_stored_specialization_module(case, order):
    def inst(op, *operands):
        return (((len(operands) + 1) << 16) | op, *operands)

    before_store = {
        "load_before_store": inst(61, 8, 39, 29),
        "branch_local": inst(249, 37) + inst(248, 37),
        "cross_branch": inst(249, 37) + inst(248, 37),
    }
    after_store = {
        "branch": inst(249, 38) + inst(248, 38),
        "cross_branch": inst(249, 38) + inst(248, 38),
        "escape": inst(57, 1, 39, 40, 29),
        "overwrite": inst(62, 29, 13),
        "restart": inst(257, 31, 8) + inst(256, 31, 8),
        "ended": inst(257, 31, 8),
    }
    branch_join = case.startswith("branch_join")
    stores = inst(62, 30, 13, 2, 4)
    if branch_join:
        stores = (
            inst(171, 50, 51, 24, 4)
            + inst(250, 51, 37, 38)
            + inst(248, 37)
            + stores
            + inst(249, 41)
            + inst(248, 38)
            + inst(62, 30, 49, 2, 4)
            + inst(249, 41)
            + inst(248, 41)
        )
        if case == "branch_join_escape":
            stores += inst(57, 1, 39, 40, 29)
    if case == "first_member":
        pointer = inst(124, 18, 32, 29)
    elif case == "whole_load":
        pointer = inst(83, 14, 32, 29)
    elif case == "ordinary_access_chain":
        pointer = inst(66, 18, 32, 29, 4, 4, 5)
    else:
        # Skip the outer struct's first member via a typed pointer bitcast.
        # The last index selects a lane inside that struct's array member.
        element = 5 if case == "nonzero_pointer_arithmetic" else 4
        index = (
            24
            if case in ("dynamic", "branch_join_dynamic")
            else (6 if case == "out_of_bounds" else 5)
        )
        pointer = inst(124, 17, 33, 29) + inst(70, 18, 32, 33, element, 4, index)
    load_type = 8 if case == "whole_load" else 2
    access = (1,) if case == "volatile" else (2, 4)
    words = (
        0x07230203,
        0x00010000,
        0,
        52 if branch_join else 45,
        0,
        *inst(14, 2, 2),
        *inst(15, 6, 26, ord("K")),
        *inst(71, 9, 1, 0),
        *inst(71, 10, 1, 1),
        *(inst(71, 45, 1, 2) + inst(71, 46, 1, 3) if branch_join else ()),
        *(inst(72, 8, 0, 35, 4) if case == "explicit_layout" else ()),
        *(inst(71, 7, 6, 8) if case == "explicit_stride" else ()),
        *inst(19, 1),
        *inst(21, 2, 32, 0),
        *inst(21, 3, 8, 0),
        *(inst(20, 50) if branch_join else ()),
        *inst(43, 2, 4, 0),
        *inst(43, 2, 5, 1),
        *inst(43, 2, 6, 2),
        *inst(28, 7, 2, 6),
        *inst(30, 20, 7),
        *inst(30, 8, 20),
        *inst(32, 14, 7, 8),
        *inst(32, 15, 8, 8),
        *inst(32, 16, 5, load_type),
        *inst(32, 17, 7, 20),
        *inst(32, 18, 7, 2),
        *inst(32, 19, 7, 3),
        *inst(33, 25, 1, 16, 2),
        *inst(33, 21, 1, 14),
        *inst(50, 2, 9, 1),
        *inst(50, 2, 10, 7),
        *inst(51, 7, 11, 9, 10),
        *inst(51, 20, 12, 11),
        *inst(51, 8, 13, 12),
        *(
            inst(50, 2, 45, 3)
            + inst(50, 2, 46, 5)
            + inst(51, 7, 47, 45, 46)
            + inst(51, 20, 48, 47)
            + inst(51, 8, 49, 48)
            if branch_join
            else ()
        ),
        *inst(54, 1, 26, 0, 25),
        *inst(55, 16, 23),
        *inst(55, 2, 24),
        *inst(248, 27),
        *inst(59, 14, 29, 7),
        *inst(121, 15, 30, 29),
        *inst(124, 19, 31, 29),
        *inst(256, 31, 8),
        *before_store.get(case, ()),
        *stores,
        *after_store.get(case, ()),
        *pointer,
        *inst(61, load_type, 35, 32, *access),
        *inst(62, 23, 35),
        *inst(257, 31, 8),
        *inst(253),
        *inst(56),
        *inst(54, 1, 40, 0, 21),
        *inst(55, 14, 42),
        *inst(248, 43),
        *inst(253),
        *inst(56),
    )
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("case", "leaves"),
    [
        ("first_member", {0}),
        ("access_chain", {1}),
        ("ordinary_access_chain", {1}),
        ("whole_load", {0, 1}),
        ("branch", {1}),
        ("branch_local", {1}),
        ("cross_branch", {0, 1}),
        ("branch_join", {1, 3}),
        ("branch_join_dynamic", {0, 1, 2, 3}),
        ("branch_join_escape", {0, 1, 2, 3}),
        ("dynamic", {0, 1}),
        ("escape", {0, 1}),
        ("explicit_layout", {0, 1}),
        ("explicit_stride", {0, 1}),
        ("ended", {0, 1}),
        ("load_before_store", {0, 1}),
        ("nonzero_pointer_arithmetic", {0, 1}),
        ("out_of_bounds", {0, 1}),
        ("overwrite", {0, 1}),
        ("restart", {0, 1}),
        ("volatile", {0, 1}),
    ],
)
def test_specialization_loads_narrow_only_proven_local_accesses(case, leaves, order):
    data = _locally_stored_specialization_module(case, order)
    spec_ids = {0, 1, 2, 3} if case.startswith("branch_join") else {0, 1}
    assert read_specialization_uses(data, spec_ids) == {"K": leaves}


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


@pytest.mark.parametrize(
    ("new_width", "extra", "expected"),
    [
        (16, None, True),
        (8, None, False),
        (None, None, False),
        (16, "alternate", False),
        (16, "unread", False),
    ],
)
def test_stored_kernel_spec_sizes_need_a_unique_registered_image(
    tmp_path, new_width, extra, expected
):
    sibling = "_ZTS1J"
    row = {
        **_row({KERNEL: [], sibling: []}),
        "kernels": [KERNEL, sibling],
        "registered_kernel_count": [2],
        "spec_constant_count": [2],
        "spec_constants": {"s": None},
    }

    def stored(side, width, extra_rows):
        observed = {sibling: {"s": 8}}
        if width is not None:
            observed[KERNEL] = {"s": width}
        binary = AbiSnapshot(library="lib.so", version=side)
        binary.elf = _metadata({**row, "kernel_spec_sizes": observed}, *extra_rows)
        path = tmp_path / f"{side}.json"
        save_snapshot(binary, path)
        elf = load_snapshot(path).elf
        assert elf is not None
        return elf

    extra_rows = []
    if extra == "alternate":
        extra_rows.append({**row, "spec_constants": {}})
    elif extra == "unread":
        extra_rows.append({**row, "kernels": [], "registered_kernel_count": None})
    new = stored("new", new_width, extra_rows)
    assert new.sycl_kernel_requirements[0]["kernel_spec_sizes"][sibling] == {"s": 8}
    assert [
        (c.kind.value, c.symbol, c.field_name, c.old_value, c.new_value)
        for c in compare_sycl_kernels(stored("old", 8, []), new)
    ] == (
        [("sycl_spec_constant_size_changed", "s", f"{KERNEL} on spir64", "8", "16")]
        if expected
        else []
    )


@pytest.mark.parametrize("case", ["members", "legacy", "padding", "disagreement"])
def test_stored_image_defaults_require_agreed_member_boundaries(tmp_path, case):
    old_default = "010000000000000003000000"
    new_default = (
        "05000000ff00000007000000"
        if case == "padding"
        else ("050000000000000007000000")
    )

    def stored(side, default, *, legacy=False, disagreement=False):
        row = {
            **_row({KERNEL: []}),
            "spec_constants": {"s": 12},
            "spec_defaults": {"s": default},
        }
        if not legacy:
            row["spec_default_members"] = {
                "s": [
                    {"offset": 0, "value": default[:8]},
                    {"offset": 8, "value": default[16:]},
                ]
            }
        image_rows = [row]
        if disagreement:
            image_rows.append(
                {
                    **row,
                    "spec_default_members": {
                        "s": [
                            {"offset": 0, "value": default[:4]},
                            {"offset": 8, "value": default[16:]},
                        ]
                    },
                }
            )
        binary = AbiSnapshot(library="lib.so", version=side)
        binary.elf = _metadata(*image_rows)
        path = tmp_path / f"{side}.json"
        save_snapshot(binary, path)
        evidence = load_snapshot(path).elf
        assert evidence is not None
        for saved, original in zip(
            evidence.sycl_kernel_requirements, image_rows, strict=True
        ):
            assert saved.get("spec_default_members") == original.get(
                "spec_default_members"
            )
        return evidence

    old = stored("old", old_default, legacy=case == "legacy")
    new = stored("new", new_default, disagreement=case == "disagreement")
    observed = [
        (c.field_name, c.old_value, c.new_value)
        for c in compare_sycl_kernels(old, new)
        if c.kind.value == "sycl_spec_constant_default_changed"
    ]
    if case == "members":
        assert observed == [
            ("byte offset 0", "0x01000000", "0x05000000"),
            ("byte offset 8", "0x03000000", "0x07000000"),
        ]
    else:
        assert observed == [(None, "0x" + old_default, "0x" + new_default)]


@pytest.mark.parametrize(
    ("old_full", "new_full", "offset", "value", "size", "alternate", "scope"),
    [
        (False, False, 4, "05000000", 8, False, "member"),
        (True, False, 4, "05000000", 8, False, "member"),
        (False, True, 4, "05000000", 8, False, "member"),
        (True, True, 4, "05000000", 8, False, "whole"),
        (False, False, 4, "01000000", 8, False, None),
        (False, False, 0, "05000000", 8, False, None),
        (False, False, 4, "0500", 8, False, None),
        (False, False, 4, "05000000", 16, False, None),
        (False, False, 4, "05000000", 8, True, None),
    ],
)
def test_stored_member_defaults_compare_matching_byte_ranges(
    tmp_path, old_full, new_full, offset, value, size, alternate, scope
):
    def stored(side, full, member, width, extra_image=False):
        row = {
            **_row({KERNEL: []}),
            "registered_kernel_count": [1],
            "spec_constant_count": [2],
            "spec_constants": {"s": None},
            "spec_defaults": {"s": None},
            "kernel_spec_sizes": {KERNEL: {"s": width}},
        }
        observed = [member]
        if full:
            observed.insert(0, {"offset": 0, "value": "00000000"})
            row["kernel_spec_defaults"] = {KERNEL: {"s": "00000000" + member["value"]}}
        row["kernel_spec_default_members"] = {KERNEL: {"s": observed}}
        binary = AbiSnapshot(library="lib.so", version=side)
        competing = {
            **_row({KERNEL: []}),
            "registered_kernel_count": [1],
            "spec_constant_count": [0],
        }
        binary.elf = _metadata(row, competing) if extra_image else _metadata(row)
        path = tmp_path / f"{side}.json"
        save_snapshot(binary, path)
        evidence = load_snapshot(path).elf
        assert evidence.sycl_kernel_requirements[0]["kernel_spec_default_members"] == {
            KERNEL: {"s": observed}
        }
        return evidence

    old = stored("old", old_full, {"offset": 4, "value": "01000000"}, 8)
    new = stored("new", new_full, {"offset": offset, "value": value}, size, alternate)
    observed = [
        (c.symbol, c.field_name, c.old_value, c.new_value)
        for c in compare_sycl_kernels(old, new)
        if c.kind.value == "sycl_spec_constant_default_changed"
    ]
    expected = []
    if scope == "member":
        expected.append(
            ("s", f"{KERNEL} on spir64 at byte offset 4", "0x01000000", "0x05000000")
        )
    elif scope == "whole":
        expected.append(
            ("s", f"{KERNEL} on spir64", "0x0000000001000000", "0x0000000005000000")
        )
    assert observed == expected
