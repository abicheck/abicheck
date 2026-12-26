# SPDX-License-Identifier: Apache-2.0
"""Optional binary facts about base access and direct loads (ADR-062 D19)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.elf_facts import ElfMetadata
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "ELF_RDI_LOAD32_OFFSETS",
    "ELF_RTTI_ACCESS",
    "ELF_RTTI_BASE_OFFSETS",
    "apply_elf_access_facts",
    "sync_elf_access_facts",
]


def _rtti_access_codec(value: Any) -> Any:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and name.startswith("_ZTI")
        and isinstance(edges, dict)
        and all(
            isinstance(base, str) and base.startswith("_ZTI") and isinstance(flag, bool)
            for base, flag in edges.items()
        )
        for name, edges in value.items()
    ):
        raise ValueError("expected RTTI name to direct base public flags")
    return value


ELF_RTTI_ACCESS: ExtensionFact[dict[str, Any]] = ExtensionFact(
    name="abicheck.elf_rtti_access",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="direct-base public access is unknown",
    owner="ADR-062",
    encode=_rtti_access_codec,
    decode=_rtti_access_codec,
)


def _rtti_offsets_codec(value: Any) -> Any:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and name.startswith("_ZTI")
        and isinstance(offsets, dict)
        and all(
            isinstance(base, str) and base.startswith("_ZTI") and type(offset) is int
            for base, offset in offsets.items()
        )
        for name, offsets in value.items()
    ):
        raise ValueError("expected RTTI name to direct base byte offsets")
    return value


ELF_RTTI_BASE_OFFSETS: ExtensionFact[dict[str, Any]] = ExtensionFact(
    name="abicheck.elf_rtti_base_offsets",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="direct-base offsets are unknown",
    owner="ADR-062",
    encode=_rtti_offsets_codec,
    decode=_rtti_offsets_codec,
)


def _load_offsets(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and name
        and "\x00" not in name
        and type(offset) is int
        and 0 < offset < 2**31
        for name, offset in value.items()
    ):
        raise ValueError("expected ELF export names and positive disp32 offsets")
    return value


ELF_RDI_LOAD32_OFFSETS: ExtensionFact[dict[str, int]] = ExtensionFact(
    name="abicheck.elf_rdi_load32_offsets",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="direct loads from the first pointer argument are unknown",
    owner="ADR-095",
    encode=_load_offsets,
    decode=_load_offsets,
)

_ACCESS_FACTS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("rtti_access", ELF_RTTI_ACCESS),
    ("rtti_base_offsets", ELF_RTTI_BASE_OFFSETS),
    ("rdi_load32_offsets", ELF_RDI_LOAD32_OFFSETS),
)


def sync_elf_access_facts(
    elf: ElfMetadata,
    write: Callable[[ExtensionFact[Any], Any], None],
    drop: Callable[[ExtensionFact[Any]], None],
) -> None:
    for attr, descriptor in _ACCESS_FACTS:
        value = getattr(elf, attr)
        if value is None:
            drop(descriptor)
        else:
            write(descriptor, value)


def apply_elf_access_facts(
    elf: ElfMetadata, read: Callable[[ExtensionFact[Any]], Fact[Any]]
) -> None:
    for attr, descriptor in _ACCESS_FACTS:
        access = read(descriptor)
        if access.status is FactStatus.PRESENT:
            setattr(elf, attr, access.value)
        elif access.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(
                f"snapshot's {descriptor.name} extension fact is unreadable"
            )
