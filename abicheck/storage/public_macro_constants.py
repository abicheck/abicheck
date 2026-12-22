# SPDX-License-Identifier: Apache-2.0
"""Snapshot extension for optional public integer macro observations."""

from .extension_fact_types import ExtensionFact, ReaderSemantics
from .fact_payload_validation import validated_str_map

__all__ = ["PUBLIC_MACRO_CONSTANTS"]

PUBLIC_MACRO_CONSTANTS: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.public_macro_constants",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="public integer macro observations were not observed",
    owner="ADR-062",
    encode=validated_str_map,
    decode=validated_str_map,
)
