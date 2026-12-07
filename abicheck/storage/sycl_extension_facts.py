# SPDX-License-Identifier: Apache-2.0
"""Extension facts carrying the SYCL device-image reads of an ELF binary."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "ELF_SYCL_DEVICE_EXPORTS",
    "ELF_SYCL_ENTRY_POINTS",
    "ELF_SYCL_FACTS",
    "ELF_SYCL_IMAGES",
    "ELF_SYCL_KERNEL_REQUIREMENTS",
    "ELF_SYCL_TARGET_KERNELS",
    "apply_sycl_elf_facts",
    "merge_device_exports",
    "split_device_exports",
    "sync_sycl_elf_facts",
]


def _sycl_images_codec(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not all(
        isinstance(row, dict)
        and all(
            isinstance(row.get(key), str) for key in ("section", "target", "format")
        )
        for row in value
    ):
        raise ValueError("invalid SYCL image inventory")
    return value


ELF_SYCL_IMAGES = ExtensionFact(
    name="abicheck.elf_sycl_images",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="embedded image coverage unknown",
    owner="ADR-062",
    encode=_sycl_images_codec,
    decode=_sycl_images_codec,
)


def _sycl_kernel_requirements_codec(value: Any) -> list[dict[str, Any]]:
    def ints(v: Any) -> bool:
        return v is None or (isinstance(v, list) and all(isinstance(i, int) for i in v))

    def sizes(v: Any) -> bool:
        return isinstance(v, dict) and all(
            isinstance(k, str) and (n is None or isinstance(n, int))
            for k, n in v.items()
        )

    def field_ok(key: str, v: Any) -> bool:
        if key == "kernels":
            return isinstance(v, list) and all(isinstance(k, str) for k in v)
        if key in ("device_globals", "spec_constants"):
            return sizes(v)
        if key == "spec_defaults":
            return isinstance(v, dict) and all(
                isinstance(k, str) and (d is None or isinstance(d, str))
                for k, d in v.items()
            )
        return ints(v)

    if not isinstance(value, list) or not all(
        isinstance(row, dict)
        and isinstance(row.get("kernels"), list)
        and all(field_ok(k, v) for k, v in row.items())
        for row in value
    ):
        raise ValueError("invalid SYCL kernel requirements")
    return value


ELF_SYCL_KERNEL_REQUIREMENTS = ExtensionFact(
    name="abicheck.elf_sycl_kernel_requirements",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device-image kernel requirements not read",
    owner="ADR-062",
    encode=_sycl_kernel_requirements_codec,
    decode=_sycl_kernel_requirements_codec,
)


def _sycl_device_exports_codec(value: Any) -> list[list[str] | None]:
    if not isinstance(value, list) or not all(
        row is None or (isinstance(row, list) and all(isinstance(s, str) for s in row))
        for row in value
    ):
        raise ValueError("invalid SYCL device exports")
    return value


# Each image's ``SYCL/exported symbols``, one entry per kernel-requirements row
# (``None``: the image lists none). A fact of its own, not a row key, so a
# reader that predates it keeps the requirements readable (ADR-062 D19).
ELF_SYCL_DEVICE_EXPORTS = ExtensionFact(
    name="abicheck.elf_sycl_device_exports",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device-image exports not read",
    owner="ADR-062",
    encode=_sycl_device_exports_codec,
    decode=_sycl_device_exports_codec,
)


def split_device_exports(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[list[str] | None] | None]:
    """The rows without their exports, and the exports per row (``None`` when
    no image lists any)."""
    exports = [row.get("exported_symbols") for row in rows]
    bare = [{k: v for k, v in row.items() if k != "exported_symbols"} for row in rows]
    return bare, (exports if any(e is not None for e in exports) else None)


def merge_device_exports(
    rows: list[dict[str, Any]], exports: list[list[str] | None] | None
) -> list[dict[str, Any]]:
    """Put each image's exports back on its row; a count that disagrees with
    the rows is unreadable, not a guess."""
    if exports is None:
        return rows
    if len(exports) != len(rows):
        raise SnapshotError("SYCL device exports do not match the device images")
    return [
        row if names is None else {**row, "exported_symbols": names}
        for row, names in zip(rows, exports)
    ]


def sync_sycl_elf_facts(
    elf: Any,
    write: Callable[[ExtensionFact[Any], Any], None],
    drop: Callable[[ExtensionFact[Any]], None],
) -> None:
    """Write image inventories, kernel requirements, and device exports."""
    rows = elf.sycl_kernel_requirements
    bare, exports = split_device_exports(rows) if rows is not None else (None, None)
    image_facts = ((fact, getattr(elf, attr)) for attr, fact, _ in _IMAGE_FACTS)
    for fact, value in (
        *image_facts,
        (ELF_SYCL_KERNEL_REQUIREMENTS, bare),
        (ELF_SYCL_DEVICE_EXPORTS, exports),
    ):
        if value is None:
            drop(fact)
        else:
            write(fact, value)


def apply_sycl_elf_facts(elf: Any, read: Callable[[ExtensionFact[Any]], Any]) -> None:
    """Read the kernel requirements with each image's exports back on its row.

    Raises ``SnapshotError`` when either fact is present but unreadable."""
    for attr, descriptor, description in _IMAGE_FACTS:
        evidence = read(descriptor)
        if evidence.status is FactStatus.PRESENT:
            setattr(elf, attr, evidence.value)
        elif evidence.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(f"snapshot's {description} is unreadable")
    kernels, exports = read(ELF_SYCL_KERNEL_REQUIREMENTS), read(ELF_SYCL_DEVICE_EXPORTS)
    for fact in (kernels, exports):
        if fact.status not in (FactStatus.PRESENT, FactStatus.NOT_COLLECTED):
            raise SnapshotError("snapshot's SYCL kernel requirements are unreadable")
    if kernels.status is FactStatus.PRESENT:
        present = exports.status is FactStatus.PRESENT
        elf.sycl_kernel_requirements = merge_device_exports(
            kernels.value, exports.value if present else None
        )


def _entry_points_codec(value: Any) -> dict[str, list[str] | None]:
    if not isinstance(value, dict) or value.keys() - {"kernels"}:
        raise ValueError("invalid SYCL entry-point evidence")
    names = value.get("kernels")
    if names is not None and (
        not isinstance(names, list) or not all(isinstance(name, str) for name in names)
    ):
        raise ValueError("invalid SYCL entry-point names")
    return value


ELF_SYCL_ENTRY_POINTS = ExtensionFact(
    name="abicheck.elf_sycl_entry_points",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="indexed SPIR-V entry points not read",
    owner="ADR-062",
    encode=_entry_points_codec,
    decode=_entry_points_codec,
)


def _target_kernels_codec(value: Any) -> dict[str, list[str] | None]:
    if not isinstance(value, dict) or any(
        not isinstance(target, str)
        or not target
        or (
            names is not None
            and (
                not isinstance(names, list)
                or not all(isinstance(n, str) for n in names)
            )
        )
        for target, names in value.items()
    ):
        raise ValueError("invalid SYCL target kernel inventory")
    return value


ELF_SYCL_TARGET_KERNELS = ExtensionFact(
    name="abicheck.elf_sycl_target_kernels",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="target-specific SPIR-V inventory not read",
    owner="ADR-062",
    encode=_target_kernels_codec,
    decode=_target_kernels_codec,
)


ELF_SYCL_FACTS = (
    ELF_SYCL_DEVICE_EXPORTS,
    ELF_SYCL_ENTRY_POINTS,
    ELF_SYCL_IMAGES,
    ELF_SYCL_KERNEL_REQUIREMENTS,
    ELF_SYCL_TARGET_KERNELS,
)


_IMAGE_FACTS = (
    ("sycl_images", ELF_SYCL_IMAGES, "embedded SYCL image inventory"),
    ("sycl_entry_points", ELF_SYCL_ENTRY_POINTS, "SYCL entry-point inventory"),
    ("sycl_target_kernels", ELF_SYCL_TARGET_KERNELS, "SYCL target kernel inventory"),
)
