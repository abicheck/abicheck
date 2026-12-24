# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The evidence tier of one ``ChangeKind``: designed, or derived from ADR-093."""

from __future__ import annotations

from typing import Any

from evidence_tiers import EVIDENCE_TIER_BY_KIND, TIER_ORDER, tier_rank

#: Evidence atom (ADR-093 D1) -> the ladder tier that first supplies it.
_TIER_OF_SOURCE: dict[str, str] = dict(
    zip(("B", "D", "H", "BD", "S", "G"), TIER_ORDER, strict=True)
)


def evidence_tier_for_kind(kind: str, observable_at: Any) -> str | None:
    """The weakest tier at which *kind* can be reported, or ``None`` if unknown.

    The designed tier in :data:`EVIDENCE_TIER_BY_KIND` wins. A kind without one
    takes it from the catalog's ``observable_at``: each alternative needs its
    strongest source, and the cheapest alternative is enough.
    """
    if kind in EVIDENCE_TIER_BY_KIND:
        return EVIDENCE_TIER_BY_KIND[kind]
    if not isinstance(observable_at, tuple):
        return None
    needs = [
        max((_TIER_OF_SOURCE[str(source)] for source in alt), key=tier_rank)
        for entry in observable_at
        for alt in entry.alternatives
    ]
    return min(needs, key=tier_rank) if needs else None
