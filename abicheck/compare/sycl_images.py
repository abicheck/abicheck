# SPDX-License-Identifier: Apache-2.0
"""Compare embedded image inventories at the coverage the reader established."""

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import ElfMetadata

_LEGACY_FORMAT = {"Zstd+ELF": "ELF", "Zstd+SPIR-V": "SPIR-V"}


def compare_sycl_images(old: ElfMetadata, new: ElfMetadata) -> list[Change]:
    before, after = old.sycl_images, new.sycl_images
    if not before and not after:
        return []

    def complete(rows: list[dict[str, str]] | None) -> bool:
        return rows is not None and all(
            row["target"] and row["format"] != "unknown" for row in rows
        )

    if not complete(before) or not complete(after):
        return [
            make_change(ChangeKind.SYCL_IMAGE_COVERAGE_UNKNOWN, symbol="sycl::images")
        ]

    assert before is not None and after is not None
    indexed = all(
        all(row.get("image_indexed") == "yes" for row in side)
        for side in (before, after)
    )

    def layout(rows: list[dict[str, str]]) -> str:
        items = [
            f"{row['target']} ({row['format'] if indexed else _LEGACY_FORMAT.get(row['format'], row['format'])}, {row['section']})"
            for row in rows
        ]
        # Older dumps counted sections. Project the new rows to that same
        # granularity before calling packaging changed.
        return ", ".join(sorted(items if indexed else set(items)))

    removed = {r["target"] for r in before} - {r["target"] for r in after}
    if removed and not after:
        # A new container with an unfamiliar name could hold the old targets.
        return [
            make_change(ChangeKind.SYCL_IMAGE_COVERAGE_UNKNOWN, symbol="sycl::images")
        ]
    if removed:
        return [
            make_change(ChangeKind.SYCL_IMAGE_TARGET_REMOVED, symbol=t)
            for t in sorted(removed)
        ]
    if layout(before) != layout(after):
        return [
            make_change(
                ChangeKind.SYCL_IMAGE_PACKAGING_CHANGED,
                symbol="sycl::images",
                old=layout(before),
                new=layout(after),
            )
        ]
    return []


def compare_sycl(old: ElfMetadata, new: ElfMetadata) -> list[Change]:
    """Image inventory changes, then kernel launch-requirement changes."""
    from .sycl_kernels import compare_sycl_kernels

    images = compare_sycl_images(old, new)
    before, after = old.sycl_target_kernels or {}, new.sycl_target_kernels or {}
    became_unreadable = any(
        before[target] is not None and after[target] is None
        for target in before.keys() & after.keys()
    )
    if became_unreadable and not any(
        change.kind == ChangeKind.SYCL_IMAGE_COVERAGE_UNKNOWN for change in images
    ):
        images.append(
            make_change(ChangeKind.SYCL_IMAGE_COVERAGE_UNKNOWN, symbol="sycl::images")
        )
    return images + compare_sycl_kernels(old, new)
