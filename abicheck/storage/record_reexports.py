# SPDX-License-Identifier: Apache-2.0
"""Snapshot extension for compiler-resolved namespace using declarations."""

from __future__ import annotations

from typing import Any

from .extension_fact_types import ExtensionFact, ReaderSemantics
from .fact_payload_validation import validated_str_map

__all__ = ["ENUM_USING_BINDINGS", "PUBLIC_RECORD_REEXPORTS"]

PUBLIC_RECORD_REEXPORTS: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.public_record_reexports",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="namespace record re-exports were not observed",
    owner="ADR-062",
    encode=validated_str_map,
    decode=validated_str_map,
)


def _enum_using_bindings(value: Any) -> dict[str, dict[str, str] | None]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError("expected a map from scope name to enumerator bindings")
    return {
        scope: None if row is None else validated_str_map(row)
        for scope, row in sorted(value.items())
    }


ENUM_USING_BINDINGS: ExtensionFact[dict[str, dict[str, str] | None]] = ExtensionFact(
    name="abicheck.enum_using_bindings",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="enumerator imports were not observed",
    owner="ADR-062",
    encode=_enum_using_bindings,
    decode=_enum_using_bindings,
)
