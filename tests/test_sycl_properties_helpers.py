"""Defensive paths of the DPC++ property-set reader, on hand-built memory.

Every case is a malformed or truncated record a real offload wrapper never
emits; the reader must answer "unreadable" (``None`` / skipped), never a
value it did not read.
"""

from __future__ import annotations

import struct

import pytest

from abicheck.extract import sycl_properties as sp
from abicheck.extract.sycl_images import _aot_target
from abicheck.storage.sycl_extension_facts import ELF_SYCL_IMAGES

BASE = 0x1000


class _Mem(sp._Image):
    """An image over one flat buffer at BASE, with an explicit pointer map."""

    def __init__(self, data: bytes, rel: dict[int, int] | None = None) -> None:
        self.data = data
        self.rel = rel or {}

    def read(self, address: int, size: int) -> bytes | None:
        at = address - BASE
        if at < 0 or at + size > len(self.data):
            return None
        return self.data[at : at + size]


def _blob(*words: int) -> bytes:
    body = struct.pack(f"<{len(words)}I", *words)
    return struct.pack("<Q", 8 * len(body)) + body


@pytest.mark.parametrize(
    ("kind", "value", "size", "data"),
    [
        (2, None, 16, b""),  # no value pointer
        (2, BASE, 4, b""),  # shorter than the bit-size header
        (2, BASE, 16, b""),  # value outside the image
        (2, BASE, 14, _blob(1) + b"\0\0"),  # body not a whole number of elements
        (3, BASE, 16, _blob(1, 2)),  # a string property is not a requirement
    ],
)
def test_unreadable_requirement_is_none(kind, value, size, data):
    assert sp._value(_Mem(data), "aspects", kind, value, size) is None


def test_unknown_requirement_width_is_none():
    assert sp._value(_Mem(_blob(1, 2)), "unknown", 2, BASE, 16) is None


def test_uint32_requirement_is_the_size_field():
    assert sp._value(_Mem(b""), "reqd_sub_group_size", 1, None, 16) == [16]


@pytest.mark.parametrize(
    ("kind", "value", "size", "data"),
    [
        (1, BASE, 16, _blob(4, 0)),  # not a byte array
        (2, None, 16, b""),  # no value pointer
        (2, BASE, 16, b""),  # value outside the image
    ],
)
def test_unreadable_device_global_size_is_none(kind, value, size, data):
    assert sp._device_global_size(_Mem(data), kind, value, size) is None


@pytest.mark.parametrize(
    ("data", "members", "size"),
    [
        (_blob(3, 0, 4, 2, 4, 4), ((3, 0, 4), (2, 4, 4)), 8),
        (
            _blob(2, 0, 1, 3, 4, 4, 4, 8, 1, sp._NO_ID, 9, 3),
            ((2, 0, 1), (3, 4, 4), (4, 8, 1)),
            12,
        ),
    ],
)
def test_specialization_layout(data, members, size):
    layout = sp._specialization_layout(_Mem(data), 2, BASE, len(data))
    assert layout == sp._SpecializationLayout(members, size)
    assert layout.first_id == min(member[0] for member in members)


@pytest.mark.parametrize(
    "data",
    [
        _blob(0, 0, 4, 0),  # incomplete descriptor
        _blob(sp._NO_ID, 0, 4),  # only padding
        _blob(3, 0, 4, 3, 4, 4),  # duplicate id
        _blob(3, 0, 4, 4, 2, 4),  # overlapping bytes
    ],
)
def test_unreadable_specialization_layout(data):
    assert sp._specialization_layout(_Mem(data), 2, BASE, len(data)) is None


def test_interleaved_specialization_layouts_have_no_defaults_or_widths():
    order = [
        ("a", sp._SpecializationLayout(((0, 0, 4), (2, 4, 4)), 8)),
        ("b", sp._SpecializationLayout(((1, 0, 4),), 4)),
    ]
    assert sp._defaults(bytes(12), order) == ({"a": None, "b": None}, [])


def test_missing_default_blob_preserves_specialization_layouts():
    layouts = [
        ("s", sp._SpecializationLayout(((0, 0, 4), (1, 4, 4)), 8)),
        ("s", sp._SpecializationLayout(((2, 0, 4),), 4)),
    ]
    defaults, constants = sp._defaults(None, layouts)
    assert defaults == {"s": None}
    assert {
        spec_id: item.layout.size
        for spec_id, item in sp._duplicate_specializations(constants).items()
    } == {
        0: 8,
        1: 8,
        2: 4,
    }


@pytest.mark.parametrize(
    ("blob", "order", "expected"),
    [
        (None, [(0, "a", 4)], {"a": None}),
        (b"\1\0\0\0", [(None, "a", 4)], {"a": None}),  # layout unread
        (b"\1\0", [(0, "a", 4)], {"a": None}),  # blob too short
        (b"\1\0\0\0", [(0, "a", 2)], {"a": None}),  # unexplained bytes
        (b"\2\0\1\0", [(1, "b", 2), (0, "a", 2)], {"a": "0200", "b": "0100"}),
    ],
)
def test_defaults_split_in_id_order(blob, order, expected):
    layouts = [
        (
            name,
            sp._SpecializationLayout(((spec_id, 0, size),), size)
            if spec_id is not None
            else None,
        )
        for spec_id, name, size in order
    ]
    assert sp._defaults(blob, layouts)[0] == expected


def _prop(name_at: int, kind: int, size: int) -> bytes:
    return struct.pack("<QQIIQ", name_at, 0, kind, 0, size)


def test_properties_skip_unnamed_and_reject_bad_bounds():
    name = b"aspects\0"
    table = _prop(0, 1, 8) * 2
    mem = _Mem(table + name, {BASE: BASE + len(table)})
    # Second property has no relocated name: skipped.
    assert sp._properties(mem, BASE, BASE + len(table)) == [("aspects", (1, None, 8))]
    assert sp._properties(mem, BASE + 32, BASE) == []  # end before begin
    assert sp._properties(mem, BASE, BASE + 31) == []  # not whole records


@pytest.mark.parametrize("raw", [b"", b"\x01\x02\0", b"\x80\0", b"unterminated"])
def test_unprintable_or_empty_name_is_none(raw):
    assert _Mem(raw).cstr(BASE) is None


def test_name_reads_up_to_the_terminator():
    assert _Mem(b"SYCL/x\0junk").cstr(BASE) == "SYCL/x"


@pytest.mark.parametrize("layout", ["legacy", "versioned"])
def test_registration_reader_recovers_names_without_optimization_records(layout):
    # The fixture follows the two host entry structs from DPC++ compiler.hpp.
    if layout == "legacy":
        entry = struct.pack("<QQQii", 0, 0, 0, 0, 0)
        name_offset = 8
    else:
        entry = struct.pack("<QHHI5Q", 0, 1, 8, 0, 0, 0, 0, 0, 0)
        name_offset = 24
    names = b"_ZTS1K\0_ZTS1L\0"
    end = BASE + 2 * len(entry)
    pointers = {BASE + name_offset: end, BASE + len(entry) + name_offset: end + 7}
    assert sp._entry_names(_Mem(entry * 2 + names, pointers), BASE, end) == {
        "_ZTS1K",
        "_ZTS1L",
    }
    assert sp._entry_names(_Mem(entry * 2 + names, pointers), BASE, end - 1) is None
    del pointers[BASE + len(entry) + name_offset]
    assert sp._entry_names(_Mem(entry * 2 + names, pointers), BASE, end) is None


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (b"\x7fELF\x02\x01" + b"\0" * 12 + struct.pack("<H", 62), "spir64_x86_64"),
        (b"\x7fELF\x02\x02" + b"\0" * 12 + struct.pack(">H", 62), "spir64_x86_64"),
        (b"\x7fELF\x02\x01" + b"\0" * 12 + struct.pack("<H", 205), ""),
        (b"\x7fELF\x02\x03" + b"\0" * 14, ""),  # unknown byte order
        (b"\x03\x02\x23\x07" + b"\0" * 16, ""),  # SPIR-V, not ELF
    ],
)
def test_aot_target(header, expected):
    assert _aot_target(header) == expected


def test_spirv_subgroup_change_is_visible_without_host_launch_property(tmp_path):
    from abicheck.compare.sycl_kernels import compare_sycl_kernels
    from abicheck.model import AbiSnapshot
    from abicheck.model.elf_facts import ElfMetadata
    from abicheck.serialization import load_snapshot, save_snapshot
    from abiforge.run.sycl_images import spirv_scalar_argument

    def image(size):
        row = {"kernels": ["scalar"]}
        sp._read_spirv_evidence(
            "spir64",
            spirv_scalar_argument(32, "<", subgroup_size=size),
            {"scalar"},
            {"scalar"},
            row,
            {},
        )
        assert "reqd_sub_group_size" not in row
        assert row["kernel_execution_modes"] == {"scalar": {"subgroup_size": size}}
        snapshot = AbiSnapshot(
            library="libexample.so",
            version=str(size),
            elf=ElfMetadata(sycl_kernel_requirements=[row]),
        )
        document = tmp_path / f"{size}.json"
        save_snapshot(snapshot, document)
        restored = load_snapshot(document)
        assert restored.elf is not None
        return restored.elf

    old, new = image(8), image(16)
    findings = compare_sycl_kernels(old, new)
    assert [
        (change.kind.value, change.symbol, change.old_value, change.new_value)
        for change in findings
    ] == [
        (
            "sycl_kernel_launch_size_required",
            "scalar",
            "{'reqd_sub_group_size': [8]}",
            "{'reqd_sub_group_size': [16]}",
        ),
    ]
    old.sycl_kernel_requirements[0].pop("kernel_execution_modes")
    assert compare_sycl_kernels(old, new) == []


def test_spirv_resource_increase_requires_an_observed_previous_requirement():
    from abicheck.compare.sycl_kernels import compare_sycl_kernel_launch
    from abicheck.model.change_catalog.kinds import ChangeKind

    def image(requirements):
        return [
            {
                "kernel_arguments": {"target": "spir64"},
                "kernel_execution_modes": {"kernel": requirements},
            }
        ]

    old = image({"shared_local_memory_size": 0, "named_barrier_count": 0})
    new = image({"shared_local_memory_size": 2048, "named_barrier_count": 1})
    (change,) = compare_sycl_kernel_launch("kernel", old, new)
    assert change.kind is ChangeKind.SYCL_KERNEL_DEVICE_RESOURCES_INCREASED
    assert (
        change.old_value == "{'shared_local_memory_size': 0, 'named_barrier_count': 0}"
    )
    assert (
        change.new_value
        == "{'shared_local_memory_size': 2048, 'named_barrier_count': 1}"
    )
    assert compare_sycl_kernel_launch("kernel", new, old) == []
    assert compare_sycl_kernel_launch("kernel", image({}), new) == []


@pytest.mark.parametrize(
    "value",
    [
        None,
        [{"section": "s", "target": "t"}],
        [{"section": 1, "target": "t", "format": "f"}],
    ],
)
def test_image_inventory_codec_rejects(value):
    with pytest.raises(ValueError):
        ELF_SYCL_IMAGES.decode(value)
