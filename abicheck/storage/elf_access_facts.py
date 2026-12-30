# SPDX-License-Identifier: Apache-2.0
"""Optional binary facts about base access and direct loads (ADR-062 D19)."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.covariant_vbase import VbaseWords
from ..model.elf_facts import ElfMetadata
from ..model.fact import Fact
from ..model.secondary_destructors import MethodVcalls
from ..model.sysv_return_state import STATE_MASK
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "ELF_RDI_LOAD32_OFFSETS",
    "ELF_SYSV_RETURN_STATES",
    "ELF_RTTI_ACCESS",
    "ELF_RTTI_BASE_OFFSETS",
    "ELF_RTTI_LOCAL_VTABLE_SIZES",
    "ELF_RTTI_VIRTUAL_BASE_WORDS",
    "ELF_RTTI_VERIFIED_VIRTUAL_BASE_OFFSETS",
    "ELF_SECONDARY_COVARIANT_VCALLS",
    "ELF_SECONDARY_DESTRUCTOR_SLOTS",
    "ELF_SECONDARY_DESTRUCTOR_PREFIXES",
    "ELF_SECONDARY_DESTRUCTOR_VCALLS",
    "ELF_SECONDARY_METHOD_VCALLS",
    "ELF_SECONDARY_VERIFIED_VCALL_TOPS",
    "ELF_SECONDARY_VERIFIED_COVARIANT_RESULTS",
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


def _return_states(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and name
        and "\x00" not in name
        and type(mask) is int
        and 0 <= mask <= STATE_MASK
        for name, mask in value.items()
    ):
        raise ValueError("expected ELF export names and SysV return-state masks")
    return value


ELF_SYSV_RETURN_STATES: ExtensionFact[dict[str, int]] = ExtensionFact(
    name="abicheck.elf_sysv_return_states",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="SysV return-state preservation is unknown",
    owner="ADR-062",
    encode=_return_states,
    decode=_return_states,
)


def _secondary_slots_codec(value: Any) -> Any:
    if not isinstance(value, dict):
        raise ValueError("expected a map of exported vtables to secondary slots")
    result = {}
    for table, groups in value.items():
        if (
            not isinstance(table, str)
            or not table.startswith("_ZTV")
            or not isinstance(groups, dict)
        ):
            raise ValueError("expected an exported Itanium vtable name and slot groups")
        rows = {}
        for adjustment, slots in groups.items():
            if (
                not isinstance(adjustment, str)
                or not adjustment.isascii()
                or not adjustment.isdigit()
                or adjustment.startswith("0")
                or len(adjustment) > 9
                or not isinstance(slots, (list, tuple))
                or len(slots) != 3
                or type(slots[0]) is not int
                or slots[0] < 16
                or slots[0] % 8
                or any(
                    s is not None and (not isinstance(s, str) or not s)
                    for s in slots[1:]
                )
            ):
                raise ValueError(
                    "expected a secondary adjustment and (offset, complete, deleting) slots"
                )
            rows[adjustment] = tuple(slots)
        result[table] = rows
    return result


ELF_SECONDARY_DESTRUCTOR_SLOTS: ExtensionFact[dict[str, Any]] = ExtensionFact(
    name="abicheck.elf_secondary_destructor_slots",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="secondary destructor slots were not collected",
    owner="ADR-062",
    encode=_secondary_slots_codec,
    decode=_secondary_slots_codec,
)


def _aligned_byte_key(offset: object) -> bool:
    return (
        isinstance(offset, str)
        and offset.isascii()
        and offset.isdigit()
        and len(offset) <= 19
        and str(int(offset)) == offset
        and int(offset) % 8 == 0
    )


def _secondary_destructor_prefix_codec(value: Any) -> Any:
    if not isinstance(value, dict) or not all(
        isinstance(table, str)
        and table.startswith("_ZTV")
        and isinstance(slots, dict)
        and all(
            _aligned_byte_key(offset)
            and isinstance(effect, str)
            and (
                effect == "plain"
                or (len(effect) >= 3 and effect[0] in "0123456789" and effect[1] == ":")
            )
            for offset, effect in slots.items()
        )
        for table, slots in value.items()
    ):
        raise ValueError("expected aligned destructor slots and verified entry effects")
    return value


ELF_SECONDARY_DESTRUCTOR_PREFIXES: ExtensionFact[dict[str, dict[str, str]]] = (
    ExtensionFact(
        name="abicheck.elf_secondary_destructor_prefixes",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="entry effects of secondary destructor slots were not verified",
        owner="ADR-062",
        encode=_secondary_destructor_prefix_codec,
        decode=_secondary_destructor_prefix_codec,
    )
)


def _secondary_vcalls_codec(value: Any) -> Any:
    if not isinstance(value, dict) or not all(
        isinstance(table, str)
        and table.startswith("_ZTV")
        and isinstance(words, dict)
        and all(
            _aligned_byte_key(offset) and type(word) is int and -(2**63) <= word < 2**63
            for offset, word in words.items()
        )
        for table, words in value.items()
    ):
        raise ValueError("expected vtable symbols and aligned vcall words")
    return value


ELF_SECONDARY_DESTRUCTOR_VCALLS: ExtensionFact[dict[str, dict[str, int]]] = (
    ExtensionFact(
        name="abicheck.elf_secondary_destructor_vcalls",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="secondary destructor vcall words were not collected",
        owner="ADR-062",
        encode=_secondary_vcalls_codec,
        decode=_secondary_vcalls_codec,
    )
)


ELF_RTTI_VERIFIED_VIRTUAL_BASE_OFFSETS: ExtensionFact[dict[str, dict[str, int]]] = (
    ExtensionFact(
        name="abicheck.elf_rtti_verified_virtual_base_offsets",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="virtual-base positions were not independently corroborated",
        owner="ADR-062",
        encode=ELF_RTTI_BASE_OFFSETS.encode,
        decode=ELF_RTTI_BASE_OFFSETS.decode,
    )
)

ELF_SECONDARY_VERIFIED_COVARIANT_RESULTS: ExtensionFact[dict[str, dict[str, int]]] = (
    ExtensionFact(
        name="abicheck.elf_secondary_verified_covariant_results",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="covariant return-adjustment instructions were not verified",
        owner="ADR-062",
        encode=_secondary_vcalls_codec,
        decode=_secondary_vcalls_codec,
    )
)


ELF_SECONDARY_VERIFIED_VCALL_TOPS: ExtensionFact[dict[str, dict[str, int]]] = (
    ExtensionFact(
        name="abicheck.elf_secondary_verified_vcall_tops",
        section="binary",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="physical virtual receiver thunks were not verified",
        owner="ADR-062",
        encode=_secondary_vcalls_codec,
        decode=_secondary_vcalls_codec,
    )
)


def _secondary_method_vcalls_codec(value: Any, *, prefix: str = "_ZTv") -> MethodVcalls:
    if not isinstance(value, dict):
        raise ValueError("expected a map of vtables to secondary virtual methods")
    result: MethodVcalls = {}
    for table, slots in value.items():
        if (
            not isinstance(table, str)
            or not table.startswith("_ZTV")
            or not isinstance(slots, dict)
        ):
            raise ValueError(
                "expected a vtable symbol and a map of virtual method slots"
            )
        rows = {}
        for slot, row in slots.items():
            if (
                not _aligned_byte_key(slot)
                or not isinstance(row, (list, tuple))
                or len(row) != 3
                or not isinstance(row[0], str)
                or not row[0].startswith(prefix)
                or type(row[1]) is not int
                or not 16 <= row[1] <= int(slot)
                or row[1] % 8 != 0
                or (
                    row[2] is not None
                    and (type(row[2]) is not int or not -(2**63) <= row[2] < 2**63)
                )
            ):
                raise ValueError(
                    "expected an aligned method slot, a virtual thunk and its vcall evidence"
                )
            rows[slot] = (row[0], row[1], row[2])
        result[table] = rows
    return result


ELF_SECONDARY_METHOD_VCALLS: ExtensionFact[MethodVcalls] = ExtensionFact(
    name="abicheck.elf_secondary_method_vcalls",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="secondary method vcall words were not collected",
    owner="ADR-062",
    encode=_secondary_method_vcalls_codec,
    decode=_secondary_method_vcalls_codec,
)


# Keep the existing ordinary-thunk wire domain readable by earlier builds.
ELF_SECONDARY_COVARIANT_VCALLS: ExtensionFact[MethodVcalls] = ExtensionFact(
    name="abicheck.elf_secondary_covariant_vcalls",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="secondary covariant receiver words were not collected",
    owner="ADR-062",
    encode=partial(_secondary_method_vcalls_codec, prefix="_ZTc"),
    decode=partial(_secondary_method_vcalls_codec, prefix="_ZTc"),
)


def _virtual_base_words_codec(value: Any) -> VbaseWords:
    if not isinstance(value, dict):
        raise ValueError("expected a map of RTTI descriptors to virtual bases")
    result: VbaseWords = {}
    for owner, bases in value.items():
        if (
            not isinstance(owner, str)
            or not owner.startswith("_ZTI")
            or not isinstance(bases, dict)
        ):
            raise ValueError("expected an RTTI descriptor and its direct virtual bases")
        rows = {}
        for base, row in bases.items():
            if (
                not isinstance(base, str)
                or not base.startswith("_ZTI")
                or not isinstance(row, (list, tuple))
                or len(row) != 3
                or type(row[0]) is not int
                or not 24 <= row[0] < 2**63
                or row[0] % 8 != 0
                or type(row[1]) is not int
                or not 0 <= row[1] < 2**63
                or row[1] % 8 != 0
                or (
                    row[2] is not None
                    and (type(row[2]) is not int or not -(2**63) <= row[2] < 2**63)
                )
            ):
                raise ValueError(
                    "expected a virtual base and its aligned lookup and adjustment"
                )
            rows[base] = (row[0], row[1], row[2])
        result[owner] = rows
    return result


ELF_RTTI_VIRTUAL_BASE_WORDS: ExtensionFact[VbaseWords] = ExtensionFact(
    name="abicheck.elf_rtti_virtual_base_words",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="direct virtual-base words were not collected",
    owner="ADR-062",
    encode=_virtual_base_words_codec,
    decode=_virtual_base_words_codec,
)


def _local_vtable_sizes_codec(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and name.startswith("_ZTV")
        and type(size) is int
        and 32 <= size < 2**63
        and size % 8 == 0
        for name, size in value.items()
    ):
        raise ValueError("expected local primary vtable names and aligned sizes")
    return value


ELF_RTTI_LOCAL_VTABLE_SIZES: ExtensionFact[dict[str, int]] = ExtensionFact(
    name="abicheck.elf_rtti_local_vtable_sizes",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="local primary vtable sizes were not collected",
    owner="ADR-062",
    encode=_local_vtable_sizes_codec,
    decode=_local_vtable_sizes_codec,
)


_ACCESS_FACTS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("rtti_access", ELF_RTTI_ACCESS),
    ("rtti_base_offsets", ELF_RTTI_BASE_OFFSETS),
    ("rtti_virtual_base_words", ELF_RTTI_VIRTUAL_BASE_WORDS),
    ("rtti_verified_virtual_base_offsets", ELF_RTTI_VERIFIED_VIRTUAL_BASE_OFFSETS),
    ("rtti_local_vtable_sizes", ELF_RTTI_LOCAL_VTABLE_SIZES),
    ("rdi_load32_offsets", ELF_RDI_LOAD32_OFFSETS),
    ("sysv_return_states", ELF_SYSV_RETURN_STATES),
    ("secondary_destructor_slots", ELF_SECONDARY_DESTRUCTOR_SLOTS),
    ("secondary_destructor_prefixes", ELF_SECONDARY_DESTRUCTOR_PREFIXES),
    ("secondary_destructor_vcalls", ELF_SECONDARY_DESTRUCTOR_VCALLS),
    ("secondary_method_vcalls", ELF_SECONDARY_METHOD_VCALLS),
    ("secondary_covariant_vcalls", ELF_SECONDARY_COVARIANT_VCALLS),
    ("secondary_verified_vcall_tops", ELF_SECONDARY_VERIFIED_VCALL_TOPS),
    ("secondary_verified_covariant_results", ELF_SECONDARY_VERIFIED_COVARIANT_RESULTS),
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
