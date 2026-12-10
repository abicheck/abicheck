# SPDX-License-Identifier: Apache-2.0
"""Stable identities for public constants defined by unnamed enums."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from .entities import EnumType

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot

ENUMERATOR_PREFIX = "[enumerator "
ENUMERATOR_GENERATION = 144


def comparable_enum_declarations(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[Iterable[EnumType], Iterable[EnumType]]:
    """Compare the unnamed constants only when both readers can observe them."""

    def observed(snapshot: AbiSnapshot) -> bool:
        stamp = snapshot.fact_generations
        return stamp is None or stamp[0] >= ENUMERATOR_GENERATION

    def named(snapshot: AbiSnapshot) -> Iterable[EnumType]:
        return (
            enum
            for enum in snapshot.declarations.enums
            if not enum.name.startswith(ENUMERATOR_PREFIX)
        )

    if observed(old) and observed(new):
        return old.declarations.enums, new.declarations.enums
    return named(old), named(new)
