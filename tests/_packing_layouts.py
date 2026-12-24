# SPDX-License-Identifier: Apache-2.0
"""A debug layout that shows its record is not packed."""

from __future__ import annotations

from abicheck.dwarf_metadata import DwarfMetadata, FieldInfo, StructLayout


def natural_layout(name: str) -> DwarfMetadata:
    """A char and an int with the padding between them that packing removes."""
    fields = [FieldInfo("c", "char", 0, 1), FieldInfo("i", "int", 4, 4)]
    return DwarfMetadata(
        has_dwarf=True, structs={name: StructLayout(name, 8, fields=fields)}
    )
