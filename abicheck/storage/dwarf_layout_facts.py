# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Schema v69: the ABI fact of each DWARF layout member (``FieldInfo.type_abi_fact``).

A binary-only dump's TypeField carries the fundamental-type fact its member DIE
states (extract/dwarf_abi_fact.py). The same value is persisted per member of
the ``dwarf`` block (``structs`` and the ``struct_odr_conflicts`` variants), so
the depth projection, which rebuilds record fields from that layout, keeps it.

A member whose type DWARF does not state a fundamental for (a pointer, a
struct) has no value and is written without the key, so every other document
encodes exactly as v68. A document before v69, or one without the key, decodes
to ``None`` (unset), which never proves two slots equal.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from ..errors import SnapshotError
from ..model.abi_fundamental import AbiFundamental
from .debug_extension_values import (
    DWARF_QUALIFIED_MEMBER_TYPES,
    DWARF_SYSV_ENTRY_CARRIERS,
    DWARF_VECTOR_PLACES,
)
from .extension_fact_catalog import LEGACY_BITFIELD_UNITS
from .extension_fact_types import ExtensionFact
from .fact_decode import abi_fundamental_from_json

__all__ = [
    "decode_dwarf_member_abi",
    "dwarf_layout_dicts",
    "drop_uncaptured_dwarf_layout_facts",
]

_TYPE_ABI_KEY = "type_abi_fact"


def dwarf_layout_dicts(dwarf_dict: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every layout dict under a ``dwarf`` block: ``structs`` and the further
    ODR-conflicting definitions (``struct_odr_conflicts``), in document order."""
    yield from dwarf_dict.get("structs", {}).values()
    for variants in dwarf_dict.get("struct_odr_conflicts", {}).values():
        yield from variants


def decode_dwarf_member_abi(member: dict[str, Any]) -> AbiFundamental | None:
    """A DWARF layout member's ABI fact, or ``None`` when absent or unreadable.

    A value that does not rebuild is malformed evidence and reads as unset, so
    it never proves two slots equal.
    """
    raw = member.get(_TYPE_ABI_KEY)
    if raw is None:
        return None
    try:
        return abi_fundamental_from_json(raw)
    except (KeyError, TypeError, ValueError):
        return None


def drop_uncaptured_dwarf_layout_facts(
    d: dict[str, Any], *, flat: bool = False
) -> None:
    """In place: omit uncaptured optional member evidence."""
    dwarf = d.get("dwarf")
    if not isinstance(dwarf, dict):
        return
    for layout in dwarf_layout_dicts(dwarf):
        for member in layout.get("fields", ()):
            # Persisted in the optional legacy_bitfield_units extension.
            member.pop("legacy_unit_bytes", None)
            if member.get(_TYPE_ABI_KEY) is None:
                member.pop(_TYPE_ABI_KEY, None)
            # Sectioned output carries this via the optional extension.
            if not flat or member.get("qualified_type_name") is None:
                member.pop("qualified_type_name", None)


def _dwarf_layout_variants(snap: Any) -> dict[tuple[str, int], Any]:
    layout = snap.declarations.debug_layout
    if layout is None:
        return {}
    variants = {(name, 0): record for name, record in layout.structs.items()}
    for name, records in layout.struct_odr_conflicts.items():
        for index, record in enumerate(records, start=1):
            variants[name, index] = record
    return variants


def collect_bitfield_units(snap: Any) -> list[list[Any]]:
    return [
        [name, variant, index, field.legacy_unit_bytes]
        for (name, variant), record in sorted(_dwarf_layout_variants(snap).items())
        for index, field in enumerate(record.fields)
        if field.legacy_unit_bytes is not None
    ]


def restore_bitfield_units(snap: Any, units: list[list[Any]]) -> None:
    variants = _dwarf_layout_variants(snap)
    for name, variant, index, unit in units:
        record = variants.get((name, variant))
        if (
            record is None
            or index >= len(record.fields)
            or not record.fields[index].bit_size
        ):
            raise SnapshotError("DWARF bit-field unit refers to a missing member")
        record.fields[index].legacy_unit_bytes = unit


def collect_qualified_member_types(snap: Any) -> list[list[Any]]:
    return [
        [name, variant, index, member.qualified_type_name]
        for (name, variant), record in sorted(_dwarf_layout_variants(snap).items())
        for index, member in enumerate(record.fields)
        if member.qualified_type_name is not None
    ]


def restore_qualified_member_types(snap: Any, rows: list[list[Any]]) -> None:
    variants = _dwarf_layout_variants(snap)
    for name, variant, index, type_name in rows:
        record = variants.get((name, variant))
        if record is None or index >= len(record.fields):
            raise SnapshotError("DWARF qualified type refers to a missing member")
        record.fields[index].qualified_type_name = type_name


def collect_vector_places(snap: Any) -> dict[str, str]:
    advanced = snap.declarations.debug_advanced
    return advanced.vector_places if advanced is not None else {}


def refuse_flat_vector_places(snap: Any) -> None:
    """Refuse a flat document of a snapshot with vector places: it has no field
    for them, and would read back as "not collected"."""
    if collect_vector_places(snap):
        raise SnapshotError(
            "Snapshot holds the places of wide vectors (extension fact "
            f"{DWARF_VECTOR_PLACES.name}), which a flat snapshot_to_dict document "
            "cannot carry. Write the AbiSnapshot instead: save_snapshot or "
            "write_snapshot (abicheck dump -o does the same)."
        )


def restore_vector_places(snap: Any, places: dict[str, str]) -> None:
    advanced = snap.declarations.debug_advanced
    if advanced is None:
        raise SnapshotError("vector places require advanced DWARF metadata")
    advanced.vector_places = places


def _collect_sysv_entry_carriers(snap: Any) -> dict[str, str]:
    advanced = snap.declarations.debug_advanced
    return advanced.sysv_entry_carriers if advanced is not None else {}


def _restore_sysv_entry_carriers(snap: Any, carriers: dict[str, str]) -> None:
    advanced = snap.declarations.debug_advanced
    if advanced is None:
        raise SnapshotError("SysV entry carriers require advanced DWARF metadata")
    advanced.sysv_entry_carriers = carriers


def refuse_flat_sysv_entry_carriers(snap: Any) -> None:
    if _collect_sysv_entry_carriers(snap):
        raise SnapshotError(
            f"Snapshot holds {DWARF_SYSV_ENTRY_CARRIERS.name}, which a flat "
            "snapshot_to_dict document cannot carry. Write the AbiSnapshot instead."
        )


MEMBER_FACTS: tuple[
    tuple[ExtensionFact[Any], Callable[[Any], Any], Callable[[Any, Any], None]], ...
] = (
    (DWARF_VECTOR_PLACES, collect_vector_places, restore_vector_places),
    (
        DWARF_SYSV_ENTRY_CARRIERS,
        _collect_sysv_entry_carriers,
        _restore_sysv_entry_carriers,
    ),
    (LEGACY_BITFIELD_UNITS, collect_bitfield_units, restore_bitfield_units),
    (
        DWARF_QUALIFIED_MEMBER_TYPES,
        collect_qualified_member_types,
        restore_qualified_member_types,
    ),
)
