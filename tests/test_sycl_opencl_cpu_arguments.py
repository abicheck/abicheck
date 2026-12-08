"""Intel OpenCL CPU AOT argument widths and their comparison evidence."""

from __future__ import annotations

import struct

import pytest

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_opencl_cpu_arguments import read_opencl_cpu_arguments
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.snapshot import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot
from tests._elf_sections import write_elf_sections

_KERNEL = "_ZTS1K"
_TARGET = "spir64_x86_64"
_FORMAT = "opencl-cpu-aot"


def _string(value):
    data = value.encode() + b"\0"
    return struct.pack("<I", len(data)) + data


def _kernel(name, arguments, *, attributes="", jit=("native_entry",)):
    descriptors = b"".join(
        struct.pack("<4I", kind, size, 0, 16 * index)
        for index, (kind, size) in enumerate(arguments)
    )
    return (
        b"\0"
        + _string(name)
        + struct.pack("<3I", 32, 0, len(arguments))
        + descriptors
        + struct.pack("<4I", 32, 8, 1, 0)
        + bytes(135)
        + _string(attributes)
        + bytes(31)
        + struct.pack("<I", len(jit))
        + b"".join(bytes(3) + _string(entry) + bytes(7) for entry in jit)
    )


def _metadata(*kernels, revision=32):
    return (
        struct.pack("<2I", 1, revision)
        + _string("")
        + struct.pack("<2I", 0, len(kernels))
        + b"".join(kernels)
        + bytes(20)
    )


def _image(tmp_path, meta, *, version=23, executable_type=0xFF04):
    elf = bytearray(
        write_elf_sections(
            tmp_path / "device.elf",
            [(".ocl.meta", 0, meta), (".ocl.ver", 0, struct.pack("<I", version))],
        ).read_bytes()
    )
    struct.pack_into("<H", elf, 16, executable_type)
    return bytes(elf)


def test_reads_all_kernel_records_and_isolates_unknown_argument_kinds(tmp_path):
    meta = _metadata(
        _kernel("_ZTS5Local", [(8, 8)], jit=("regular", "vectorized")),
        _kernel(_KERNEL, [(9, 8), (0, 4), (7, 12), (10, 8)], attributes="reqd"),
        _kernel("_ZTS4Zero", [], jit=()),
    )
    assert read_opencl_cpu_arguments(_image(tmp_path, meta)) == {
        "_ZTS5Local": None,
        _KERNEL: [
            "pointer<global>:8B",
            "byval:4B",
            "byval:12B",
            "pointer<constant>:8B",
        ],
        "_ZTS4Zero": [],
    }


def test_reads_opencl_resource_kinds_at_the_verified_handle_width(tmp_path):
    kinds = (11, 13, 14, 16, 17, 18, 21)
    meta = _metadata(
        _kernel(_KERNEL, [(kind, 8) for kind in kinds]),
        _kernel("_ZTS5Width", [(11, 4)]),
        _kernel("_ZTS7Unknown", [(12, 8)]),
    )
    assert read_opencl_cpu_arguments(_image(tmp_path, meta)) == {
        _KERNEL: [
            "image2d_t:8B",
            "image3d_t:8B",
            "image2d_array_t:8B",
            "image1d_t:8B",
            "image1d_array_t:8B",
            "image1d_buffer_t:8B",
            "sampler_t:8B",
        ],
        "_ZTS5Width": None,
        "_ZTS7Unknown": None,
    }


@pytest.mark.parametrize(
    "meta",
    [
        _metadata(revision=33),
        _metadata(_kernel(_KERNEL, []), _kernel(_KERNEL, [])),
        _metadata(_kernel("", [])),
        _metadata(_kernel(_KERNEL, [(0, 4)]))[:-42],
        _metadata(_kernel(_KERNEL, [])) + b"x",
    ],
)
def test_malformed_and_unknown_metadata_is_unavailable(tmp_path, meta):
    assert read_opencl_cpu_arguments(_image(tmp_path, meta)) is None


@pytest.mark.parametrize("options", [{"version": 24}, {"executable_type": 3}])
def test_only_reads_the_known_opencl_executable_container(tmp_path, options):
    meta = _metadata(_kernel(_KERNEL, [(0, 4)]))
    assert read_opencl_cpu_arguments(_image(tmp_path, meta, **options)) is None


@pytest.mark.parametrize("encoding", [_FORMAT, "spirv"])
def test_persisted_native_widths_compare_only_with_matching_encoding(
    tmp_path, encoding
):
    def persisted(version, argument, format_name):
        snapshot = AbiSnapshot(library="libsy.so", version=version)
        snapshot.elf = ElfMetadata(
            sycl_kernel_requirements=[
                {
                    "kernels": [_KERNEL],
                    "kernel_arguments": {
                        "target": _TARGET,
                        "format": format_name,
                        "arguments": {_KERNEL: [argument]},
                    },
                }
            ]
        )
        path = tmp_path / f"{version}.json"
        save_snapshot(snapshot, path)
        return load_snapshot(path).elf

    old = persisted("old", "byval:4B", _FORMAT)
    new = persisted("new", "byval:8B", encoding)
    assert old is not None and new is not None
    changes = compare_sycl_kernels(old, new)
    if encoding == _FORMAT:
        assert [
            (c.kind.value, c.field_name, c.old_value, c.new_value) for c in changes
        ] == [("sycl_kernel_argument_abi_changed", _TARGET, "(byval:4B)", "(byval:8B)")]
    else:
        assert changes == []
