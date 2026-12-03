# SPDX-License-Identifier: Apache-2.0
"""Pair two callable alias target observations without guessing missing types."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.availability import FactStatus
from ..model.declarator_qualifiers import canonicalize_literal_exception_suffix
from ..model.identity import EntityKind

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ..model.fact import Fact
    from ..model.semantic_ir import CanonicalEntity, SemanticIR


def _observed(fact: Fact[str]) -> str | None:
    return fact.value if fact.status is FactStatus.PRESENT else None


def _paired_resolved_targets(
    old_entity: CanonicalEntity, new_entity: CanonicalEntity
) -> tuple[str, str] | None:
    old_signature = _observed(old_entity.nested_callable_alias_signature)
    new_signature = _observed(new_entity.nested_callable_alias_signature)
    if old_signature is not None and new_signature is not None:
        return old_signature, new_signature
    old_target = _observed(old_entity.callable_alias_target)
    new_target = _observed(new_entity.callable_alias_target)
    if old_target is not None and new_target is not None:
        return old_target, new_target
    return None


def paired_alias_targets(
    old_type: str,
    new_type: str,
    old_entity: CanonicalEntity,
    new_entity: CanonicalEntity,
) -> tuple[str, str]:
    """Use the strongest callable evidence backed by both operands."""
    if resolved := _paired_resolved_targets(old_entity, new_entity):
        return resolved
    old_suffix = _observed(old_entity.callable_alias_suffix)
    new_suffix = _observed(new_entity.callable_alias_suffix)
    if (
        old_suffix is not None
        and new_suffix is not None
        and old_entity.canonical_spelling.is_present
        and new_entity.canonical_spelling.is_present
    ):
        return old_type + old_suffix, new_type + new_suffix
    return old_type, new_type


def _unique_written_aliases(
    ir: SemanticIR | None, written: Mapping[str, str]
) -> dict[str, CanonicalEntity]:
    """Index callable evidence for consumers whose alias keys are bare names."""
    if ir is None:
        return {}
    seen: set[str] = set()
    targets: dict[str, CanonicalEntity] = {}
    for occ, declaration in ir.occurrences.items():
        if occ.entity_id.kind is not EntityKind.TYPEDEF:
            continue
        name = occ.entity_id.leaf_name
        if name in seen:
            targets.pop(name, None)
        elif (
            name in written
            and written[name].strip() == declaration.canonical_spelling.value
            and (
                declaration.nested_callable_alias_signature.is_present
                or declaration.callable_alias_target.is_present
            )
        ):
            targets[name] = declaration
        seen.add(name)
    return targets


def equivalent_callable_aliases(
    old_ir: SemanticIR | None,
    new_ir: SemanticIR | None,
    old_written: Mapping[str, str],
    new_written: Mapping[str, str],
) -> set[str]:
    """Aliases whose two unambiguous resolved targets are equal."""
    old_aliases = _unique_written_aliases(old_ir, old_written)
    new_aliases = _unique_written_aliases(new_ir, new_written)
    equivalent = set()
    for name in old_aliases.keys() & new_aliases.keys():
        resolved = _paired_resolved_targets(old_aliases[name], new_aliases[name])
        if resolved is not None and canonicalize_literal_exception_suffix(
            resolved[0]
        ) == canonicalize_literal_exception_suffix(resolved[1]):
            equivalent.add(name)
    return equivalent
