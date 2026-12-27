# SPDX-License-Identifier: Apache-2.0
"""Snapshot extension for the alias-free type of each declaration slot."""

from __future__ import annotations

from .extension_fact_types import ExtensionFact, ReaderSemantics
from .fact_payload_validation import validated_str_map

__all__ = ["RESOLVED_SLOT_TYPES"]

#: Keys: :func:`abicheck.model.resolved_type.slot_key`. Values: its ``render``.
RESOLVED_SLOT_TYPES: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.resolved_slot_types",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="only the written spelling of each slot is known",
    owner="ADR-062",
    encode=validated_str_map,
    decode=validated_str_map,
)
