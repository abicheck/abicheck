"""Native SYCL argument ABI, product pairing and snapshot persistence."""

from __future__ import annotations

import struct

import pytest
import yaml

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_images import _image
from abicheck.extract.sycl_zebin_arguments import read_zebin_arguments
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.snapshot import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot
from tests._elf_sections import write_elf_sections

_KERNEL = "_ZTS1K"
_PVC = "spir64_gen@12.60.7"
_BMG = "spir64_gen@20.1.0"
_KIND = "sycl_kernel_argument_abi_changed"


def _note(config: int) -> bytes:
    return struct.pack("<3I8sI", 8, 4, 6, b"IntelGT\0", config)


def _elf(tmp_path, text, *, notes=_note(0x030F0007), machine=205):
    return write_elf_sections(
        tmp_path / "device.elf",
        [(".note.intelgt.compat", 7, notes), (".ze_info", 0xFF000011, text.encode())],
        machine=machine,
    ).read_bytes()


def _document(payload):
    return yaml.safe_dump(
        {
            "version": "1.74",
            "kernels": [{"name": _KERNEL, "payload_arguments": payload}],
        }
    )


def _value(index, size, *, source=None, offset=4):
    entry = {
        "arg_type": "arg_byvalue",
        "arg_index": index,
        "size": size,
        "offset": offset,
    }
    if source is not None:
        entry["source_offset"] = source
    return entry


@pytest.mark.parametrize("destination", [16, 40])
def test_argument_width_uses_source_bytes_and_skips_implicit_payload(
    tmp_path, destination
):
    pointer = dict(
        arg_type="arg_bypointer",
        addrmode="stateless",
        addrspace="global",
        arg_index=0,
        offset=0,
        size=8,
    )
    payload = [
        _value(1, 3),
        {"arg_type": "global_id_offset", "offset": 32, "size": 12},
        _value(1, 4, source=8, offset=destination),
        pointer,
    ]
    assert read_zebin_arguments(_elf(tmp_path, _document(payload))) == (
        "12.60.7",
        {_KERNEL: ["pointer<global>:8B", "byval:12B"]},
    )


def _bindless_image(**changes):
    return {
        "arg_type": "arg_bypointer",
        "arg_index": 0,
        "offset": 8,
        "size": 8,
        "addrmode": "bindless",
        "addrspace": "image",
        "image_type": "image_2d",
        "access_type": "readonly",
        **changes,
    }


def _bindless_sampler(**changes):
    return {
        "arg_type": "arg_bypointer",
        "arg_index": 1,
        "offset": 0,
        "size": 8,
        "addrmode": "bindless",
        "addrspace": "sampler",
        "sampler_type": "texture",
        "sampler_index": 0,
        **changes,
    }


@pytest.mark.parametrize(
    ("kind", "access", "expected"),
    [
        ("image_1d", "readonly", "image1d_t[read_only]:8B"),
        ("image_1d_array", "writeonly", "image1d_array_t[write_only]:8B"),
        ("image_buffer", "readonly", "image1d_buffer_t[read_only]:8B"),
        ("image_2d", "readwrite", "image2d_t[read_write]:8B"),
        ("image_2d_array", "readonly", "image2d_array_t[read_only]:8B"),
        ("image_3d", "readonly", "image3d_t[read_only]:8B"),
    ],
)
def test_bindless_image_and_sampler_use_resource_types(
    tmp_path, kind, access, expected
):
    payload = [
        _bindless_sampler(sampler_index=3),
        _bindless_image(image_type=kind, access_type=access),
    ]
    assert read_zebin_arguments(_elf(tmp_path, _document(payload))) == (
        "12.60.7",
        {_KERNEL: [expected, "sampler_t:8B"]},
    )


@pytest.mark.parametrize(
    "payload",
    [
        [_bindless_image(addrmode="stateful")],
        [_bindless_image(size=4)],
        [_bindless_image(image_type="image_cube")],
        [_bindless_image(access_type=["readonly"])],
        [_bindless_image(), _bindless_sampler(sampler_index=-1)],
        [_bindless_image(), _bindless_sampler(sampler_type="invalid")],
    ],
)
def test_unsupported_bindless_resource_is_unknown(tmp_path, payload):
    assert read_zebin_arguments(_elf(tmp_path, _document(payload))) == (
        "12.60.7",
        {_KERNEL: None},
    )


@pytest.mark.parametrize(
    "payload",
    [
        [_value(1, 4)],
        [_value(0, 4), _value(0, 8)],
        [_value(0, 4, source=65535)],
        [_value(True, 4)],
        [_value(0, 0)],
        [{"arg_type": "arg_byvalue", "offset": 0, "size": 4}],
        [
            {
                "arg_type": "arg_bypointer",
                "arg_index": 0,
                "offset": 0,
                "size": 8,
                "addrmode": "bindless",
                "addrspace": "global",
            }
        ],
    ],
)
def test_ambiguous_payload_is_unknown_for_the_kernel(tmp_path, payload):
    assert read_zebin_arguments(_elf(tmp_path, _document(payload))) == (
        "12.60.7",
        {_KERNEL: None},
    )


@pytest.mark.parametrize(
    "notes", [b"", _note(0x030F0007)[:-1], _note(1 << 22) * 2, _note(64)]
)
def test_no_product_identity_means_no_comparable_evidence(tmp_path, notes):
    assert read_zebin_arguments(
        _elf(tmp_path, _document([_value(0, 4)]), notes=notes)
    ) == ("", None)


@pytest.mark.parametrize(
    "text",
    [
        "not a mapping",
        "version: '2.0'\nkernels: []",
        "version: '1.74'\nkernels: []\nkernels: []",
        "version: '1.74'\ninfo: &info []\nkernels: *info",
        "version: '1.74'\nkernels: [{name: K}, {name: K}]",
    ],
)
def test_unknown_metadata_keeps_the_observed_product(tmp_path, text):
    assert read_zebin_arguments(_elf(tmp_path, text)) == ("12.60.7", None)


def test_image_target_requires_proven_payload_boundaries(tmp_path):
    native = _elf(tmp_path, "metadata unreadable")
    assert _image(native, True, indexed=True) == (_PVC, "ELF", None)
    assert _image(native + native, True) == ("", "unknown", None)


def _row(target, arguments, *, encoding="zebin"):
    return {
        "kernels": [_KERNEL],
        "kernel_arguments": {
            "target": target,
            "format": encoding,
            "arguments": arguments,
        },
    }


def test_native_products_pair_by_ip_after_snapshot_reload(tmp_path):
    old_rows = [
        _row(_PVC, {_KERNEL: ["byval:4B"]}),
        _row(_BMG, {_KERNEL: ["byval:16B"]}),
    ]
    new_rows = [
        _row(_BMG, {_KERNEL: ["byval:16B"]}),
        _row(_PVC, {_KERNEL: ["byval:8B"]}),
    ]

    def persisted(name, rows):
        snapshot = AbiSnapshot(library="libsy.so", version=name)
        snapshot.elf = ElfMetadata(sycl_kernel_requirements=rows)
        path = tmp_path / f"{name}.json"
        save_snapshot(snapshot, path)
        return load_snapshot(path).elf

    old, new = persisted("old", old_rows), persisted("new", new_rows)
    assert old and new
    assert [
        (change.kind.value, change.field_name, change.old_value, change.new_value)
        for change in compare_sycl_kernels(old, new)
    ] == [(_KIND, _PVC, "(byval:4B)", "(byval:8B)")]


@pytest.mark.parametrize(
    "rows",
    [
        [_row(_PVC, {_KERNEL: ["i64"]}, encoding="spirv")],
        [_row(_PVC, {_KERNEL: ["byval:8B"]}), _row("spir64_gen", None)],
        [_row(_PVC, {_KERNEL: ["byval:8B"]}), _row(_PVC, None)],
    ],
)
def test_unknown_native_alternates_or_other_encodings_do_not_pair(rows):
    old = ElfMetadata(sycl_kernel_requirements=[_row(_PVC, {_KERNEL: ["byval:4B"]})])
    assert compare_sycl_kernels(old, ElfMetadata(sycl_kernel_requirements=rows)) == []
