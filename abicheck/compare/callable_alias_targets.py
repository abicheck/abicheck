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


def paired_alias_targets(
    old_type: str,
    new_type: str,
    old_entity: CanonicalEntity,
    new_entity: CanonicalEntity,
) -> tuple[str, str]:
    """Use the strongest callable evidence backed by both operands."""
    old_signature = _observed(old_entity.nested_callable_alias_signature)
    new_signature = _observed(new_entity.nested_callable_alias_signature)
    if old_signature is not None and new_signature is not None:
        return old_signature, new_signature
    old_target = _observed(old_entity.callable_alias_target)
    new_target = _observed(new_entity.callable_alias_target)
    if old_target is not None and new_target is not None:
        return old_target, new_target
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


def unique_callable_alias_targets(
    ir: SemanticIR | None, written: Mapping[str, str]
) -> dict[str, str]:
    """Index callable evidence for consumers whose alias keys are bare names."""
    if ir is None:
        return {}
    seen: set[str] = set()
    targets: dict[str, str] = {}
    for occ, declaration in ir.occurrences.items():
        if occ.entity_id.kind is not EntityKind.TYPEDEF:
            continue
        name = occ.entity_id.leaf_name
        if name in seen:
            targets.pop(name, None)
        elif (
            name in written
            and written[name].strip() == declaration.canonical_spelling.value
            and (target := _observed(declaration.callable_alias_target)) is not None
        ):
            targets[name] = canonicalize_literal_exception_suffix(target)
        seen.add(name)
    return targets
