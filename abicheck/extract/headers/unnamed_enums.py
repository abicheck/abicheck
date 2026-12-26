# SPDX-License-Identifier: Apache-2.0
"""Produce stable declaration identities for unnamed enumerators."""

from __future__ import annotations

from ...model.entities import EnumMember, EnumType
from ...model.identity import Anonymous, LocalToFunction, ScopePath, entity_id_for_enum
from ...model.unnamed_enums import ENUMERATOR_PREFIX
from .scope_segments import ANONYMOUS_NAMESPACE


def unnamed_enumerators(
    members: list[EnumMember],
    scope: ScopePath,
    flat_scope: tuple[str, ...],
    location: str | None,
    *,
    underlying_type: str = "?",
) -> list[EnumType]:
    """Keep the constants independently of how the header groups them."""
    if any(
        isinstance(segment, LocalToFunction)
        or (isinstance(segment, Anonymous) and segment.kind == ANONYMOUS_NAMESPACE)
        for segment in scope
    ):
        return []
    # An unnamed record adds no name: its constants belong to the nearest scope
    # that has one, which in C is the file.
    scope = tuple(s for s in scope if not isinstance(s, Anonymous))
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
