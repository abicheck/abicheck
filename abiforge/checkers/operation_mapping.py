# SPDX-License-Identifier: Apache-2.0
"""Candidate detector associations only. No combination here defines ground truth."""

from __future__ import annotations

from abiforge.checkers.kind_catalog import kind_names

CANDIDATES = {
    "array-member-address": ("TYPE_FIELD_OFFSET_CHANGED", "TYPE_SIZE_CHANGED"),
    "argument-transport": (
        "CALLING_CONVENTION_CHANGED",
        "FUNC_PARAMS_CHANGED",
        "TYPE_SIZE_CHANGED",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    "return-transport": (
        "CALLING_CONVENTION_CHANGED",
        "FUNC_RETURN_CHANGED",
        "STRUCT_RETURN_CONVENTION_CHANGED",
        "TYPE_SIZE_CHANGED",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    "symbol-resolution": (
        "FUNC_REMOVED",
        "FUNC_VISIBILITY_CHANGED",
        "SYMBOL_VERSION_NODE_REMOVED",
    ),
    "symbol-version": (
        "SYMBOL_VERSION_NODE_REMOVED",
        "SYMBOL_MOVED_VERSION_NODE",
        "SYMBOL_VERSION_ALIAS_CHANGED",
    ),
    "static-lifetime": ("SYMBOL_BINDING_LOST_UNIQUE", "SYMBOL_BINDING_BECAME_UNIQUE"),
}


def mapping() -> dict[str, object]:
    """Keep both sides of the join visible when the checker catalog changes."""
    catalog = set(kind_names())
    by_kind: dict[str, list[str]] = {}
    for operation, names in CANDIDATES.items():
        if len(names) != len(set(names)):
            raise ValueError(f"duplicate detector for {operation}")
        for kind in names:
            by_kind.setdefault(kind, []).append(operation)
    return {
        "candidate_operations": {
            k: by_kind[k] for k in sorted(by_kind.keys() & catalog)
        },
        "missing_kinds": sorted(by_kind.keys() - catalog),
        "unclassified": sorted(catalog - by_kind.keys()),
    }
