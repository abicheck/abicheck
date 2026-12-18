# SPDX-License-Identifier: Apache-2.0
"""Typed probes of the record acquisition, raw types detector and policy seams."""

from __future__ import annotations

from dataclasses import dataclass

from abicheck.compare.record_layout import record_layout_index
from abicheck.diff_types import _diff_types
from abicheck.model.semantic_ir_record_layout import entity_layout
from abicheck.model.snapshot import AbiSnapshot
from abiforge.checkers.abicheck import CHECKER
from abiforge.checkers.protocol import Judgement
from abiforge.model.finding import Finding


@dataclass(frozen=True)
class AddressFacts:
    size_bits: int | None
    tag_bits: int | None
    sibling_bits: int | None


def acquired(snap: AbiSnapshot) -> AddressFacts:
    """Read the same two fact channels the detector actually consumes."""
    declarations = snap.declarations
    rows = [t for t in declarations.types if (t.qualified_name or t.name) == "Row"]
    if len(rows) != 1:
        return AddressFacts(None, None, None)
    row = rows[0]
    index = record_layout_index(
        snap.canonical_ir, declarations.types, snap.elf, declarations.functions
    )
    size, _ = entity_layout(index.entity_for(row))

    def offset(name: str) -> int | None:
        members = [f for f in row.fields if f.name == name]
        return members[0].offset_bits if len(members) == 1 else None

    return AddressFacts(
        size.value if size.is_present else None, offset("tag"), offset("sibling")
    )


def compare(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[tuple[Finding, ...], Judgement]:
    """Capture raw rows before suppression and classification, then score the public result."""
    raw = tuple(
        Finding(
            kind=ch.kind.name,
            symbol=ch.symbol,
            qualified_name=ch.qualified_name,
            field_name=ch.field_name,
            old_value=ch.old_value,
            new_value=ch.new_value,
        )
        for ch in _diff_types(old, new)
    )
    return raw, CHECKER.judge(old, new)
