# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot
from abicheck.model.build_mode_facts import BuildMode, BuildModeProvenance
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata
from abicheck.serialization import load_snapshot, save_snapshot

_COMPILER = "Intel(R) oneAPI DPC++/C++ Compiler "
_OLD = _COMPILER + "2025.3.3 (2025.3.3.20260319)"
_NEW = _COMPILER + "2026.2.1 (2026.2.1.20261114)"
_KIND = ChangeKind.SYCL_KERNEL_ASPECT_REQUIRED
_KERNEL = "_ZTS1K"


def _stored(
    path: Path,
    aspects: list[int],
    comment: str,
    *,
    image_layout: int | None = None,
) -> AbiSnapshot:
    row = {
        "kernels": [_KERNEL],
        "aspects": aspects,
        "kernel_arguments": {"target": "spir64", "arguments": {}},
    }
    if image_layout is not None:
        row["aspect_layout"] = [image_layout]
    save_snapshot(
        AbiSnapshot(
            library="lib.so",
            version=path.stem,
            elf=ElfMetadata(sycl_kernel_requirements=[row]),
            build_mode=BuildMode(provenance=BuildModeProvenance(raw_comment=comment)),
        ),
        path,
    )
    return load_snapshot(path)


@pytest.mark.parametrize(
    ("old", "new", "before", "after"),
    [
        ([28], [27], None, None),
        ([26, 27, 28], [25, 26, 27], None, None),
        ([27], [27], "usm_atomic_shared_allocations", "atomic64"),
        ([6, 28], [5, 6, 27], "atomic64, fp64", "atomic64, fp16, fp64"),
        ([28], [28], "atomic64", "ext_intel_device_info_uuid"),
    ],
)
def test_stored_images_compare_aspect_names(
    tmp_path: Path,
    old: list[int],
    new: list[int],
    before: str | None,
    after: str | None,
) -> None:
    left = _stored(tmp_path / "old.json", old, _OLD + "\n" + _COMPILER + "2025.3.0")
    right = _stored(tmp_path / "new.json", new, _NEW)
    changes = [
        change for change in compare(left, right).changes if change.kind is _KIND
    ]
    assert [(c.old_value, c.new_value) for c in changes] == (
        [] if before is None else [(before, after)]
    )


@pytest.mark.parametrize("comment", ["", "clang version 21.0.0", _OLD + "\n" + _NEW])
def test_ambiguous_legacy_producer_does_not_invent_requirement(
    tmp_path: Path, comment: str
) -> None:
    left = _stored(tmp_path / "old.json", [28], comment)
    right = _stored(tmp_path / "new.json", [27], _NEW)
    assert all(change.kind is not _KIND for change in compare(left, right).changes)


def test_device_image_stamp_applies_even_if_the_host_used_another_compiler(
    tmp_path: Path,
) -> None:
    left = _stored(tmp_path / "old.json", [28], _NEW, image_layout=1)
    right = _stored(tmp_path / "new.json", [27], _NEW)
    assert all(change.kind is not _KIND for change in compare(left, right).changes)


@pytest.mark.parametrize("order", ["<", ">"])
def test_image_layout_reads_spirv_producer_metadata(order: str) -> None:
    from abicheck.extract.sycl_aspect_provenance import image_aspect_layout
    from abicheck.model.sycl_aspect_layout import AspectLayout

    stamp = _OLD.encode("ascii") + b"\0"
    stamp += b"\0" * (-len(stamp) % 4)
    words = struct.unpack(f"<{len(stamp) // 4}I", stamp)
    module = (0x07230203, 0x00010100, 0, 1, 0, (len(words) + 1) << 16 | 330, *words)
    assert image_aspect_layout(struct.pack(f"{order}{len(module)}I", *module)) == (
        True,
        AspectLayout.ONEAPI_2025_3,
    )
