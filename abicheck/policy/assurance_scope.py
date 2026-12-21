# SPDX-License-Identifier: Apache-2.0
"""A positive conclusion needs a nonempty, explicitly closed observation domain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["proved", "verified", "observed", "assumed", "unknown", "conflict"]


@dataclass(frozen=True)
class Obligation:
    name: str
    status: Status
    preserved: bool | None


def conclude(required: frozenset[str], checks: tuple[Obligation, ...]) -> str:
    """No inference outside required. A witnessed break suffices within it."""
    names = {c.name for c in checks}
    if not required or not all(required):
        return "unknown"
    if (
        len(names) != len(checks)
        or names - required
        or any(c.status == "conflict" for c in checks)
    ):
        return "conflict"
    strong = {"verified", "proved"}
    if any(c.preserved is False and c.status in strong | {"observed"} for c in checks):
        return "broken"
    if names != required or any(
        c.preserved is not True or c.status not in strong for c in checks
    ):
        return "unknown"
    return "preserved"


def field_scope(
    record: str, targets: tuple[str, ...], checks: tuple[Obligation, ...]
) -> dict[str, object]:
    """Versioned scope for record checks. Never infer proof from native execution."""
    comparable = len(targets) == 2 and targets[0] == targets[1] and bool(targets[0])
    return {
        "schema": 1,
        "claim": "old_public_field_starts",
        "unit": "bits",
        "record": record,
        "target": targets[0] if comparable else None,
        "observations": [
            {"side": side, "target": target, "source": source, "status": "observed"}
            for side, target in zip(("old", "new"), targets, strict=False)
            for source in ("header_layout", "dwarf_layout")
        ],
        "fields": [
            {"field": item.name, "status": item.status, "preserved": item.preserved}
            for item in checks
            if comparable
        ],
        "assumed": [
            "stable_c_field_names",
            "header_matches_binary",
            "same_transitive_build_context",
            "sysv_lp64",
        ],
        "unverified": [
            "transitive_header_identity",
            "compiler_provenance",
            "calling_convention",
            "field_types",
            "whole_library_compatibility",
        ],
    }
