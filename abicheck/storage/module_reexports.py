# SPDX-License-Identifier: Apache-2.0
"""Snapshot extension for direct C++ module re-exports."""

from __future__ import annotations

from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["MODULE_REEXPORTS"]


def _decode(value: object) -> dict[str, tuple[str, ...] | None]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError("expected a map from named interfaces to re-export targets")
    rows: dict[str, tuple[str, ...] | None] = {}
    for key, targets in sorted(value.items()):
        if targets is None:
            rows[key] = None
        elif isinstance(targets, (list, tuple)) and all(
            isinstance(t, str) for t in targets
        ):
            rows[key] = tuple(sorted(set(targets)))
        else:
            raise TypeError("expected a list of named modules or qualified partitions")
    return rows


def _encode(value: object) -> dict[str, list[str] | None]:
    return {
        key: None if row is None else list(row) for key, row in _decode(value).items()
    }


MODULE_REEXPORTS: ExtensionFact[dict[str, tuple[str, ...] | None]] = ExtensionFact(
    name="abicheck.module_reexports",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="direct module and partition re-exports were not observed",
    owner="ADR-062",
    encode=_encode,
    decode=_decode,
)
