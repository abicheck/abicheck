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
