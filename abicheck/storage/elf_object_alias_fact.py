# SPDX-License-Identifier: Apache-2.0
"""Wire form of ELF export groups that share data storage."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.elf_facts import ElfMetadata
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "ELF_OBJECT_ALIAS_GROUPS",
    "ELF_STORAGE_ALIAS_FACTS",
    "ELF_TLS_ALIAS_GROUPS",
    "ELF_VERSIONED_OBJECT_ALIAS_GROUPS",
    "ELF_WEAK_OBJECT_ALIAS_GROUPS",
    "apply_elf_storage_alias_facts",
    "sync_elf_storage_alias_facts",
]


def _object_aliases(value: Any) -> tuple[tuple[str, ...], ...]:
    if not isinstance(value, (tuple, list)):
        raise TypeError("expected ELF object alias groups")
    seen: set[str] = set()
    groups = []
    for group in value:
        if (
            not isinstance(group, (tuple, list))
            or len(group) < 2
            or not all(isinstance(name, str) and name for name in group)
            or len(set(group)) != len(group)
            or seen.intersection(group)
        ):
            raise ValueError(
                "ELF object alias groups must contain distinct symbol names"
            )
        seen.update(group)
        groups.append(tuple(sorted(group)))
    return tuple(sorted(groups))


ELF_OBJECT_ALIAS_GROUPS: ExtensionFact[tuple[tuple[str, ...], ...]] = ExtensionFact(
    name="abicheck.elf_object_alias_groups",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="relationships between ELF data exports are unknown",
    owner="ADR-062",
    encode=_object_aliases,
    decode=_object_aliases,
)

ELF_WEAK_OBJECT_ALIAS_GROUPS: ExtensionFact[tuple[tuple[str, ...], ...]] = (
    ExtensionFact(
        name="abicheck.elf_weak_object_alias_groups",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="relationships involving weak ELF data exports are unknown",
        owner="ADR-062",
        encode=_object_aliases,
        decode=_object_aliases,
    )
)

ELF_VERSIONED_OBJECT_ALIAS_GROUPS: ExtensionFact[tuple[tuple[str, ...], ...]] = (
    ExtensionFact(
        name="abicheck.elf_versioned_object_alias_groups",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="relationships involving versioned ELF data exports are unknown",
        owner="ADR-062",
        encode=_object_aliases,
        decode=_object_aliases,
    )
)

ELF_TLS_ALIAS_GROUPS: ExtensionFact[tuple[tuple[str, ...], ...]] = ExtensionFact(
    name="abicheck.elf_tls_alias_groups",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="relationships between ELF thread-local exports are unknown",
    owner="ADR-062",
    encode=_object_aliases,
    decode=_object_aliases,
)


_AliasGroups = tuple[tuple[str, ...], ...]
ELF_STORAGE_ALIAS_FACTS = (
    ("object_alias_groups", ELF_OBJECT_ALIAS_GROUPS),
    ("tls_alias_groups", ELF_TLS_ALIAS_GROUPS),
    ("weak_object_alias_groups", ELF_WEAK_OBJECT_ALIAS_GROUPS),
    ("versioned_object_alias_groups", ELF_VERSIONED_OBJECT_ALIAS_GROUPS),
)


def sync_elf_storage_alias_facts(
    elf: ElfMetadata,
    write: Callable[[ExtensionFact[_AliasGroups], _AliasGroups], None],
    drop: Callable[[ExtensionFact[_AliasGroups]], None],
) -> None:
    for attr, descriptor in ELF_STORAGE_ALIAS_FACTS:
        if (groups := getattr(elf, attr)) is None:
            drop(descriptor)
        else:
            write(descriptor, groups)


def apply_elf_storage_alias_facts(
    elf: ElfMetadata, read: Callable[[ExtensionFact[_AliasGroups]], Fact[_AliasGroups]]
) -> None:
    for attr, descriptor in ELF_STORAGE_ALIAS_FACTS:
        aliases = read(descriptor)
        if aliases.status is FactStatus.PRESENT:
            setattr(elf, attr, aliases.value)
        elif aliases.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(
                f"snapshot's {descriptor.name} extension fact is unreadable"
            )
