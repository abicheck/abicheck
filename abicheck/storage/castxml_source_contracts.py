# SPDX-License-Identifier: Apache-2.0
"""Snapshot extension for optional native CastXML source contracts."""

from .extension_fact_types import ExtensionFact, ReaderSemantics
from .fact_payload_validation import validated_str_map

__all__ = ["CASTXML_SOURCE_CONTRACTS"]

CASTXML_SOURCE_CONTRACTS: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.castxml_source_contracts",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="native CastXML source contracts were not observed",
    owner="ADR-062",
    encode=validated_str_map,
    decode=validated_str_map,
)
