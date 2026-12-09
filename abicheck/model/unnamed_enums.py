# SPDX-License-Identifier: Apache-2.0
"""Stable identities for public constants defined by unnamed enums."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from .entities import EnumMember, EnumType
from .identity import Anonymous, LocalToFunction, ScopePath, entity_id_for_enum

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


def unnamed_enumerators(
    members: list[EnumMember],
    scope: ScopePath,
    flat_scope: tuple[str, ...],
    location: str | None,
    *,
    underlying_type: str = "?",
) -> list[EnumType]:
    """Keep the constants independently of how the header groups them."""
    if any(isinstance(segment, (Anonymous, LocalToFunction)) for segment in scope):
        return []
    declarations = []
    for member in members:
        if not member.name or member.name.startswith("__"):
            continue
        name = f"{ENUMERATOR_PREFIX}{member.name}]"
        declarations.append(
            EnumType(
                name=name,
                members=[member],
                underlying_type=underlying_type,
                source_location=location,
                qualified_name="::".join((*flat_scope, name)) if flat_scope else None,
                is_scoped=False,
                entity_id=entity_id_for_enum(scope, name),
            )
        )
    return declarations
