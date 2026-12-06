# SPDX-License-Identifier: Apache-2.0
"""Extension facts carrying the SYCL device-image reads of an ELF binary."""

from __future__ import annotations

from typing import Any

from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["ELF_SYCL_IMAGES", "ELF_SYCL_KERNEL_REQUIREMENTS"]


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
        if key in ("kernels", "exported_symbols"):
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
