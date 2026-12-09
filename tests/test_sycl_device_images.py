"""Embedded SPIR-V packaging and target coverage through ELF and snapshot IO."""

import struct
import sys

import pytest
import zstandard

from abicheck.checker import compare
from abicheck.elf_metadata import parse_elf_metadata
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot
from tests._elf_sections import write_elf_sections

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


def _kernel_entry(name, order="<"):
    literal = name + b"\0" * (-len(name) % 4)
    if order == ">":
        literal = b"".join(literal[i : i + 4][::-1] for i in range(0, len(literal), 4))
    return (
        struct.pack(f"{order}3I", ((3 + len(literal) // 4) << 16) | 15, 6, 1) + literal
    )


def _indexed_sections(payload, spans):
    names = bytearray(b"\0")
    symbols = bytearray(24)  # Mandatory null Elf64_Sym.
    for index, (offset, size) in enumerate(spans):
        symbols += struct.pack("<IBBHQQ", len(names), 1, 0, 1, offset, size)
        names += f".sycl_offloading.{index}.data\0".encode()
    return [(LEGACY, 1, payload), (".symtab", 2, symbols), (".strtab", 3, names)]


def test_legacy_image_evidence_joins_a_unique_registration_kernel_set():
    from abicheck.extract.sycl_images import _enrich_legacy_properties

    image = {
        "kernels": ["kernel"],
        "kernel_arguments": {
            "target": "spir64",
            "format": "spirv-legacy",
            "arguments": {"kernel": []},
        },
        "kernel_execution_modes": {"kernel": {"subgroup_size": 8}},
    }
    registration = {"kernels": ["kernel"], "reqd_work_group_size": [64]}
    (merged,) = _enrich_legacy_properties([registration.copy()], [image])
    assert merged["reqd_work_group_size"] == [64]
    assert merged["kernel_arguments"]["registered"] is True
    assert merged["kernel_execution_modes"] == image["kernel_execution_modes"]
    assert _enrich_legacy_properties([registration.copy()], [image, image]) == [
        registration
    ]


@pytest.mark.parametrize("compressed", [False, True])
def test_indexed_elf_recovers_names_and_rejects_unreadable_payloads(
    tmp_path, compressed
):
    little = image(2) + _kernel_entry(b"first\0")
    big_header = struct.pack(">10I", *struct.unpack("<10I", image(1)))
    big = big_header + _kernel_entry(b"second\0", ">")
    if compressed:
        little = zstandard.ZstdCompressor().compress(little)
    padding = b"\0" * 5
    payload = little + padding + big
    spans = [(0, len(little)), (len(little) + len(padding), len(big))]
    path = write_elf_sections(tmp_path / "valid", _indexed_sections(payload, spans))
    metadata = parse_elf_metadata(path)
    assert metadata.sycl_entry_points == {"kernels": ["first", "second"]}
    assert [(row["target"], row["format"]) for row in metadata.sycl_images] == [
        ("spir64", "Zstd+SPIR-V" if compressed else "SPIR-V"),
        ("spir", "SPIR-V"),
    ]

    # A local symbol index no longer accounts for the whole package.
    bad = write_elf_sections(
        tmp_path / "trailing", _indexed_sections(payload + b"x", spans)
    )
    bad_metadata = parse_elf_metadata(bad)
    assert bad_metadata.sycl_entry_points == {"kernels": None}
    assert bad_metadata.sycl_images == [
        {"section": LEGACY, "target": "", "format": "unknown"},
    ]


@pytest.mark.parametrize(
    ("payload", "fmt"),
    [
        (b"\x28\xb5\x2f\xfd" + b"\0" * 20, "unknown"),
        (image(2) + struct.pack("<3I", (3 << 16) | 15, 6, 1), "SPIR-V"),
        (image(2) + _kernel_entry(b"xxxx"), "SPIR-V"),
        (image(2) + _kernel_entry(b"\xff\0"), "SPIR-V"),
    ],
)
def test_indexed_elf_does_not_treat_unreadable_kernel_as_absent(tmp_path, payload, fmt):
    path = write_elf_sections(
        tmp_path / "lib", _indexed_sections(payload, [(0, len(payload))])
    )
    metadata = parse_elf_metadata(path)
    assert metadata.sycl_entry_points == {"kernels": None}
    assert [row["format"] for row in metadata.sycl_images] == [fmt]


@pytest.mark.parametrize("compress_split", [False, True])
def test_indexed_image_partitioning_keeps_the_same_packaging(tmp_path, compress_split):
    first = _kernel_entry(b"first\0")
    second = _kernel_entry(b"second\0")

    def capture(version, images):
        spans = []
        offset = 0
        for payload in images:
            spans.append((offset, len(payload)))
            offset += len(payload)
        path = write_elf_sections(
            tmp_path / version, _indexed_sections(b"".join(images), spans)
        )
        snapshot = AbiSnapshot(library="libdevice.so", version=version)
        snapshot.elf = parse_elf_metadata(path)
        return snapshot

    original = capture("old", [image(2) + first + second])
    split = [image(2) + first, image(2) + second]
    if compress_split:
        split = [zstandard.ZstdCompressor().compress(module) for module in split]
    changed = capture("new", split)

    assert [len(snap.elf.sycl_images) for snap in (original, changed)] == [1, 2]
    assert original.elf.sycl_entry_points == changed.elf.sycl_entry_points
    assert [
        c.kind.value
        for c in compare(original, changed).changes
        if c.kind.value.startswith("sycl_")
    ] == (["sycl_image_packaging_changed"] if compress_split else [])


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
@pytest.mark.integration
def test_embedded_images(tmp_path, before, after, expected):
    def snapshot(version, sections):
        lib = write_elf_sections(
            tmp_path / version,
            [(name, 1, payload) for name, payload in sections.items()],  # SHT_PROGBITS
        )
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


def aot(machine, order="<"):
    """A native ELF object header, as an AOT device image starts."""
    data = b"\x7fELF" + bytes([2, 1 if order == "<" else 2, 1]) + bytes(9)
    return data + struct.pack(order + "HH", 0xFF04, machine) + bytes(44)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize(
    ("machine", "expected"),
    [
        (62, "sycl_image_target_removed"),  # x86-64: spir64_x86_64
        (205, "sycl_image_coverage_unknown"),  # Intel GT: device unnamed
        (3, "sycl_image_coverage_unknown"),  # unmapped machine
    ],
)
def test_aot_image_target_from_machine(tmp_path, machine, expected, order):
    """Removing an AOT image is a removal only when its machine names a target."""
    bundle = "__CLANG_OFFLOAD_BUNDLE__sycl-"

    def snapshot(version, sections):
        lib = write_elf_sections(
            tmp_path / version, [(n, 1, p) for n, p in sections.items()]
        )
        snap = AbiSnapshot(library="libhost.so", version=version)
        snap.elf = parse_elf_metadata(lib)
        return snap

    old = snapshot(
        "old", {bundle + "spir64": image(2), bundle + "aot": aot(machine, order)}
    )
    new = snapshot("new", {bundle + "spir64": image(2)})
    kinds = [
        c.kind.value
        for c in compare(old, new).changes
        if c.kind.value.startswith("sycl_image_")
    ]
    assert kinds == [expected]


def test_unrelated_embedded_elf_is_not_an_image(tmp_path):
    """An x86-64 ELF in a section without an offload name is not a device image."""
    bundle = "__CLANG_OFFLOAD_BUNDLE__sycl-spir64"
    for name in ("blob", ".rodata.payload", "spirit"):
        lib = write_elf_sections(
            tmp_path / name.strip("."), [(bundle, 1, image(2)), (name, 1, aot(62))]
        )
        rows = parse_elf_metadata(lib).sycl_images
        assert [r["section"] for r in rows] == [bundle]


def _module(*words):
    header = (0x07230203, 0x10000, 0, 1, 0)
    return struct.pack(f"<{5 + len(words)}I", *header, *words)


@pytest.mark.parametrize(
    ("payload", "target"),
    [
        (
            _module((2 << 16) | 17, 6, (3 << 16) | 14, 2, 2),
            "spir64",
        ),  # skips OpCapability
        (_module((3 << 16) | 14, 1, 2), "spir"),
        (_module((3 << 16) | 14, 2, 1), ""),  # GLSL memory model: not SPIR
        (_module((3 << 16) | 14, 7, 2), ""),  # unknown addressing
        (_module(0), ""),  # zero-length instruction
        (_module((9 << 16) | 17, 6), ""),  # instruction longer than the module
        (_module(), ""),  # no instruction after the header
    ],
)
def test_spirv_target_from_the_memory_model(tmp_path, payload, target):
    lib = write_elf_sections(tmp_path / "lib", [(LEGACY, 1, payload)])
    rows = parse_elf_metadata(lib).sycl_images
    assert [(r["target"], r["format"]) for r in rows] == [(target, "SPIR-V")]


def _one_binary(version: int, rows: list[tuple[int, str]]) -> bytes:
    """One OffloadBinary laid out by hand from LLVM's format definition."""
    import struct as st

    stride = 24 if version == 2 else 16
    entries_at = 32
    tables_at = entries_at + 40 * len(rows)
    text_at = tables_at + stride * 2 * len(rows)
    text, tables, entries = b"", b"", b""
    for kind, triple in rows:
        entries += st.pack("<HHIQQQQ", kind, 8, 0, tables_at + len(tables), 2, 0, 0)
        for key, value in (("arch", "generic"), ("triple", triple)):
            k = text_at + len(text)
            text += key.encode() + b"\0"
            v = text_at + len(text)
            text += value.encode() + b"\0"
            pair = (
                st.pack("<QQQ", k, v, len(value))
                if version == 2
                else st.pack("<QQ", k, v)
            )
            tables += pair
    body = entries + tables + text
    size = 32 + len(body)
    last = len(rows) if version == 2 else 40  # v2: entry count; v1: entry size
    blob = (
        b"\x10\xff\x10\xad" + st.pack("<IQQQ", version, size, entries_at, last) + body
    )
    return blob + b"\0" * (-len(blob) % 8)


def _offload_binary(version: int, images: list[tuple[int, str]]) -> bytes:
    # Version 1 holds one image per binary; binaries follow one another.
    if version == 1:
        return b"".join(_one_binary(1, [row]) for row in images)
    return _one_binary(2, images)


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize(
    ("images", "expected"),
    [
        ([(2, "spir64-unknown-unknown")], [("spir64", "LLVM bitcode")]),
        (
            [(2, "spir64-unknown-unknown"), (1, "spir64_x86_64-unknown-unknown")],
            [("spir64", "LLVM bitcode"), ("spir64_x86_64", "ELF")],
        ),
        ([(5, "nvptx64-nvidia-cuda")], [("nvptx64", "PTX")]),
        # A triple that names no offload target is not guessed.
        ([(1, "x86_64-unknown-linux-gnu")], [("", "ELF")]),
    ],
)
def test_offload_binary_targets_from_their_triples(version, images, expected):
    from abicheck.extract.sycl_images import read_offload_binaries

    got = read_offload_binaries(_offload_binary(version, images))
    assert [(i["target"], i["format"]) for i in got] == expected


@pytest.mark.parametrize(
    "data", [b"", b"not an offload binary", b"\x10\xff\x10\xad" + b"\0" * 4]
)
def test_unreadable_offload_section_is_coverage_unknown(data):
    from abicheck.extract.sycl_images import read_offload_binaries

    assert read_offload_binaries(data) == [
        {"section": ".llvm.offloading", "target": "", "format": "unknown"}
    ]


def _entry_with_producer(producer: int, version: int = 2) -> bytes:
    """One OffloadBinary with a single nvptx64 entry from ``producer``."""
    import struct as st

    key, value = b"triple\0", b"nvptx64-nvidia-cuda\0"
    strings_at = 32 + 40
    table = 24 if version >= 2 else 16
    pool_at = strings_at + table
    if version >= 2:
        strtab = st.pack("<QQQ", pool_at, pool_at + len(key), len(value) - 1)
    else:
        strtab = st.pack("<QQ", pool_at, pool_at + len(key))
    body = (
        st.pack("<HHIQQQQ", 3, producer, 0, strings_at, 1, 0, 0) + strtab + key + value
    )
    size = 32 + len(body)
    size += -size % 8
    head = b"\x10\xff\x10\xad" + st.pack("<IQQQ", version, size, 32, 1)
    return (head + body).ljust(size, b"\0")


@pytest.mark.parametrize(
    ("version", "producer"),
    [(2, 1), (2, 2), (2, 4), (1, 1), (1, 2), (1, 3)],  # OpenMP, CUDA, HIP
)
def test_other_offload_producers_are_not_sycl_images(version, producer):
    from abicheck.extract.sycl_images import read_offload_binaries

    assert read_offload_binaries(_entry_with_producer(producer, version)) == []


@pytest.mark.parametrize(("version", "producer"), [(2, 8), (2, 9), (1, 4)])
def test_sycl_producer_entries_are_read(version, producer):
    from abicheck.extract.sycl_images import read_offload_binaries

    assert read_offload_binaries(_entry_with_producer(producer, version)) == [
        {"section": ".llvm.offloading", "target": "nvptx64", "format": "cubin"}
    ]


@pytest.mark.parametrize(
    "tail",
    [
        b"\x10\xff\x10\xad" + b"\x07" * 28,  # unsupported version
        b"\x10\xff\x10\xad",  # truncated header
        b"garbage!",  # not a binary
    ],
)
def test_read_prefix_followed_by_unread_bytes_keeps_coverage_unknown(tail):
    from abicheck.extract.sycl_images import read_offload_binaries

    images = read_offload_binaries(_entry_with_producer(8) + tail)
    assert images == [
        {"section": ".llvm.offloading", "target": "nvptx64", "format": "cubin"},
        {"section": ".llvm.offloading", "target": "", "format": "unknown"},
    ]


def _indexed_library(tmp_path, name, payloads):
    import shutil

    from abiforge.run.sycl_images import build_indexed_images

    if not sys.platform.startswith("linux") or shutil.which("cc") is None:
        pytest.skip("requires a native ELF C compiler")
    dst = tmp_path / ("lib" + name + ".so")
    build_indexed_images(dst, payloads)
    snapshot = AbiSnapshot(library="libdevice.so", version=name)
    snapshot.elf = parse_elf_metadata(dst)
    path = tmp_path / (name + ".json")
    save_snapshot(snapshot, path)
    return load_snapshot(path)


@pytest.mark.integration
@pytest.mark.parametrize("packaging", ["indexed", "compressed", "legacy"])
def test_embedded_globals_survive_snapshot_and_compare(tmp_path, packaging):
    import shutil
    import subprocess

    from abiforge.run.sycl_global_linkage import module

    assembler = shutil.which("spirv-as")
    if assembler is None:
        pytest.skip("requires spirv-as")
    validator = shutil.which("spirv-val")
    snapshots = []
    for side, bits in (("old", 32), ("new", 64)):
        output = tmp_path / f"{side}.spv"
        subprocess.run(
            [assembler, "-", "-o", output],
            input=module(bits=bits, untyped=packaging == "compressed", kernel=True),
            text=True,
            check=True,
        )
        if validator:
            subprocess.run([validator, output], check=True)
        payload = output.read_bytes()
        if packaging == "compressed":
            payload = zstandard.ZstdCompressor().compress(payload)
        if packaging == "legacy":
            library = write_elf_sections(tmp_path / side, [(LEGACY, 1, payload)])
            snapshot = AbiSnapshot(library="libdevice.so", version=side)
            snapshot.elf = parse_elf_metadata(library)
            saved = tmp_path / f"{side}.json"
            save_snapshot(snapshot, saved)
            snapshots.append(load_snapshot(saved))
        else:
            snapshots.append(_indexed_library(tmp_path, side, [payload]))
    changes = compare(*snapshots).changes
    assert [
        (change.symbol, change.old_value, change.new_value)
        for change in changes
        if change.kind.value == "var_type_changed"
    ] == [("runtime_table", "i32 storage=5", "i64 storage=5")]


@pytest.mark.integration
@pytest.mark.parametrize("compressed_first", [False, True])
def test_indexed_images_and_kernel_removal(tmp_path, compressed_first):
    import zstandard

    from abiforge.run.sycl_images import spirv_image

    first = spirv_image("kept")
    if compressed_first:
        first = zstandard.ZstdCompressor().compress(first)
    before = _indexed_library(tmp_path, "before", [first, spirv_image("removed")])
    after = _indexed_library(tmp_path, "after", [first, spirv_image("replacement")])
    assert [(row["target"], row["format"]) for row in before.elf.sycl_images] == [
        ("spir64", "Zstd+SPIR-V" if compressed_first else "SPIR-V"),
        ("spir64", "SPIR-V"),
    ]
    changes = [
        c.symbol
        for c in compare(before, after).changes
        if c.kind.value == "sycl_kernel_removed"
    ]
    assert changes == ["removed"]
    assert not any(
        c.kind.value.startswith("sycl_") for c in compare(before, before).changes
    )


@pytest.mark.integration
def test_section_only_snapshot_and_indexed_snapshot_agree_at_shared_granularity(
    tmp_path,
):
    from abiforge.run.sycl_images import spirv_image

    indexed = _indexed_library(
        tmp_path, "indexed", [spirv_image("one"), spirv_image("two")]
    )
    older = AbiSnapshot(library="libdevice.so", version="older")
    older.elf = parse_elf_metadata(
        write_elf_sections(
            tmp_path / "older",
            [(LEGACY, 1, image(2))],
        )
    )
    assert not any(
        c.kind.value.startswith("sycl_") for c in compare(older, indexed).changes
    )
