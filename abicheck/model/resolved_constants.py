# SPDX-License-Identifier: Apache-2.0
"""The evaluated values a header snapshot carries for its constants."""

from __future__ import annotations

from .identity import EntityKind
from .semantic_ir_legacy_adapter import render_display_name_or_leaf
from .snapshot import AbiSnapshot


def resolved_constant_values(snapshot: AbiSnapshot) -> dict[str, tuple[str, str]]:
    """``(category, value)`` of each constant with one resolved value, keyed by
    its qualified name. A name recorded twice is left out."""
    if not snapshot.from_headers or snapshot.semantic_ir is None:
        return {}
    values: dict[str, tuple[str, str]] = {}
    seen: set[str] = set()
    for occurrence, entity in snapshot.semantic_ir.occurrences.items():
        if occurrence.entity_id.kind is not EntityKind.CONSTANT:
            continue
        name = render_display_name_or_leaf(occurrence.entity_id)
        value = entity.resolved_literal_value()
        if name in seen:
            values.pop(name, None)
        elif value is not None:
            values[name] = value
        seen.add(name)
    return values
