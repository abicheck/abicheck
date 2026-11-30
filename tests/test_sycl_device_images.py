"""Embedded SPIR-V packaging and target coverage through ELF and snapshot IO."""

import shutil
import struct
import subprocess

import pytest

from abicheck.checker import compare
from abicheck.elf_metadata import parse_elf_metadata
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot

LEGACY = "__CLANG_OFFLOAD_BUNDLE__sycl-spir64"


def image(address):
    return struct.pack(
        "<10I",
        0x07230203,
        0x10000,
        0,
        1,
        0,
        (2 << 16) | 17,
        6,
        (3 << 16) | 14,
        address,
        2,
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ({LEGACY: image(2)}, {"spir64": image(2)}, "packaging_changed"),
        (
            {"spir": image(1), "spir64": image(2)},
            {"spir64": image(2)},
            "target_removed",
        ),
        ({LEGACY: image(2)}, {"spir64": b"opaque format"}, "coverage_unknown"),
    ],
)
def test_embedded_images(tmp_path, before, after, expected):
    if not shutil.which("cc") or not shutil.which("objcopy"):
        pytest.skip("ELF fixtures require cc and objcopy")
    base = tmp_path / "base.so"
    subprocess.run(
        ["cc", "-shared", "-x", "c", "-", "-o", base], input=b"int host;", check=True
    )

    def snapshot(version, sections):
        args = []
        for section, payload in sections.items():
            path = tmp_path / section
            path.write_bytes(payload)
            args.extend(["--add-section", f"{section}={path}"])
        lib = tmp_path / version
        subprocess.run(["objcopy", *args, base, lib], check=True)
        snap = AbiSnapshot(library="libhost.so", version=version)
        snap.elf = parse_elf_metadata(lib)
        document = tmp_path / (version + ".json")
        save_snapshot(snap, document)
        stored = load_snapshot(document)
        assert stored.elf.sycl_images == snap.elf.sycl_images
        return stored

    result = compare(snapshot("old", before), snapshot("new", after))
    changes = [c for c in result.changes if c.kind.value.startswith("sycl_image_")]
    assert [c.kind.value for c in changes] == [
        {
            "target_removed": "sycl_image_target_removed",
            "packaging_changed": "sycl_image_packaging_changed",
            "coverage_unknown": "sycl_image_coverage_unknown",
        }[expected]
    ]
    if expected == "target_removed":
        assert changes[0].symbol == "spir"
