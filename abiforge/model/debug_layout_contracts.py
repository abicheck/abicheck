"""C record edits whose DWARF layout facts can be checked independently of headers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DebugLayoutContract:
    name: str
    old: str
    new: str
    dwarf_kind: str
    header_kind: str
    entity: str


CASES = (
    DebugLayoutContract(
        "record_stride",
        "char bytes[4];",
        "char bytes[12];",
        "STRUCT_SIZE_CHANGED",
        "TYPE_SIZE_CHANGED",
        "Packet",
    ),
    DebugLayoutContract(
        "record_alignment",
        "_Alignas(8) char data[32];",
        "_Alignas(16) char data[32];",
        "STRUCT_ALIGNMENT_CHANGED",
        "TYPE_ALIGNMENT_CHANGED",
        "Packet",
    ),
    DebugLayoutContract(
        "member_offset",
        "int tag, flags;",
        "int flags, tag;",
        "STRUCT_FIELD_OFFSET_CHANGED",
        "TYPE_FIELD_OFFSET_CHANGED",
        "Packet::flags",
    ),
    DebugLayoutContract(
        "member_withdrawn",
        "int tag, flags;",
        "int tag;",
        "STRUCT_FIELD_REMOVED",
        "TYPE_FIELD_REMOVED",
        "Packet::flags",
    ),
    DebugLayoutContract(
        "member_precision",
        "float value;",
        "double value;",
        "STRUCT_FIELD_TYPE_CHANGED",
        "TYPE_FIELD_TYPE_CHANGED",
        "Packet::value",
    ),
)
