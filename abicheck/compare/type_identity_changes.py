# SPDX-License-Identifier: Apache-2.0
"""A slot whose type became another type of the same bare name.

``one::T *`` and ``two::T *`` are both spelled ``T *`` in a snapshot, so every
spelling comparison reads the change as nothing. Producers that resolved the
slot say which ``T`` it is (``type_identities_fact``: CastXML, the native GCC
plugin, DWARF), and this detector compares those answers.

It speaks only where the spellings are silent: a slot whose spelling changed
is already reported by the spelling detectors. The two sides must come from
the same kind of evidence, because producers may name one type differently (an
anonymous namespace, an inline one).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..detector_registry import registry
from ..diff_helpers import lookup_matched_type, make_change
from ..diff_types_surface import surface_type_maps
from ..model import AbiSnapshot, Fact, RecordType
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.qualified_name_split import skip_template_arguments
from ..model.resolved_type import (
    FIELD_SLOT,
    RETURN_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
    spells_unnamed_record,
)
from ..model.return_evidence import contextual_return_spelling
from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)
from ..name_classification import canonicalize_type_name
from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .implicit_member_surface import is_same_implicit_transfer
from .parameter_spellings import enum_parameter_spellings
from .public_surface import (
    reconciled_function_surfaces,
    reconciled_variable_surfaces,
)
from .same_type_slots import ResolvedSlots, written_alias
from .template_surface import strip_template_args

__all__ = ["identity_change"]

_Identities = Fact[tuple[str, ...]] | None


def identity_change(
    old_type: str, new_type: str, old: _Identities, new: _Identities
) -> tuple[str, str] | None:
    """The two spellings, qualified, when equal spellings name two types."""
    if (
        old is None
        or new is None
        or not old.is_present
        or not new.is_present
        or not old.value
        or not new.value
        or len(old.value) != 1
        or len(new.value) != 1
    ):
        return None
    before, after = old.value[0], new.value[0]
    if before == after or canonicalize_type_name(old_type) != canonicalize_type_name(
        new_type
    ):
        return None
    if _one_notation(before) == _one_notation(after):
        return None
    old_path, new_path = split_top_level(before, "::"), split_top_level(after, "::")
    leaf = old_path[-1]
    if (stem := leaf.partition("<")[0]) != leaf and leaf != new_path[-1]:
        return _completed_change(old_type, new_type, before, after, stem)
    if leaf != new_path[-1] or [*map(canonicalize_type_name, old_path)] == [
        *map(canonicalize_type_name, new_path)
    ]:
        return None
    if leaf not in old_type or leaf not in new_type:
        return None  # spelled through an alias, which keeps its own meaning
    return old_type.replace(leaf, before, 1), new_type.replace(leaf, after, 1)


def _one_notation(name: str) -> str:
    """*name* whichever tool wrote it: ``B<int >`` and ``B<int>`` are one type."""
    return canonical_specialization_spelling(canonicalize_type_name(name))


def _completed_change(
    old_type: str, new_type: str, before: str, after: str, stem: str
) -> tuple[str, str] | None:
    """One written ``Small<int>`` that its defaults complete to two types.

    A specialization *stem* spelled through an alias is left to the alias.
    """
    if strip_template_args(before) != strip_template_args(after):
        return None
    spelled = []
    for written, full in ((old_type, before), (new_type, after)):
        match = re.search(rf"(?:\w+::)*\b{re.escape(stem)}\s*(?=<)", written)
        if match is None:
            return None
        end = skip_template_arguments(written, match.end())
        spelled.append(f"{written[: match.start()]}{full}{written[end:]}")
    return spelled[0], spelled[1]


@registry.detector("type_identities")
def diff_type_identities(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.from_headers != new.from_headers:
        return []
    slots = ResolvedSlots(old, new)
    return [
        *_function_changes(old, new, slots),
        *_variable_changes(old, new, slots),
        *_field_changes(old, new, slots),
        *_unnamed_target_changes(old, new, slots),
    ]


def _unnamed_target_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    """An alias of a pointer to, or array of, a record that has no other name:
    its members are part of the alias, and nothing else compares them."""
    prefix = slot_key(TYPEDEF_SLOT, "")
    if not slots.one_producer:
        return
    for key in sorted(slots.old.keys() & slots.new.keys()):
        before, after = slots.old[key], slots.new[key]
        if (
            key.startswith(prefix)
            and before != after
            and spells_unnamed_record(before)
            and spells_unnamed_record(after)
        ):
            name = key.removeprefix(prefix)
            if written_alias(name, old) != written_alias(name, new):
                continue  # the spelling comparison reports it
            yield make_change(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                symbol=name,
                name=name,
                old=before,
                new=after,
            )


def _enum_names(snap: AbiSnapshot) -> frozenset[str]:
    """The enums the signature comparison resolves: those headers declare."""
    if not snap.from_headers:
        return frozenset()
    return frozenset(
        e.qualified_name or e.name for e in snap.declarations.enums if e.name
    )


def _function_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    old_enums, new_enums = _enum_names(old), _enum_names(new)
    for symbol, before, after in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new)
    ):
        entity_id = before.entity_id or after.entity_id
        returned = identity_change(
            before.return_type,
            after.return_type,
            before.return_type_identities_fact,
            after.return_type_identities_fact,
        ) or slots.resolved_change(
            (RETURN_SLOT, symbol), before.return_type, after.return_type
        )
        if returned is not None and not (
            contextual_return_spelling(before) and contextual_return_spelling(after)
        ):
            yield make_change(
                ChangeKind.FUNC_RETURN_CHANGED,
                symbol=symbol,
                name=before.name,
                old=returned[0],
                new=returned[1],
                entity_id=entity_id,
            )
        if len(before.params) != len(after.params):
            continue
        # The signature comparison spells an enum in full and reports it itself.
        if any(
            p and q and p != q
            for p, q in zip(
                enum_parameter_spellings(before, old_enums) or (),
                enum_parameter_spellings(after, new_enums) or (),
            )
        ):
            continue
        pairs = [
            identity_change(
                p.type, q.type, p.type_identities_fact, q.type_identities_fact
            )
            or slots.resolved_change((parameter_slot(i), symbol), p.type, q.type)
            for i, (p, q) in enumerate(zip(before.params, after.params, strict=True))
        ]
        if any(pairs) and not is_same_implicit_transfer(symbol, before, after):
            yield make_change(
                ChangeKind.FUNC_PARAMS_CHANGED,
                symbol=symbol,
                name=before.name,
                old=", ".join(
                    pair[0] if pair else p.type
                    for pair, p in zip(pairs, before.params, strict=True)
                ),
                new=", ".join(
                    pair[1] if pair else p.type
                    for pair, p in zip(pairs, after.params, strict=True)
                ),
                entity_id=entity_id,
            )


def _variable_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    old_variables, new_variables = reconciled_variable_surfaces(old, new)
    for symbol in sorted(old_variables.keys() & new_variables.keys()):
        before, after = old_variables[symbol], new_variables[symbol]
        pair = identity_change(
            before.type,
            after.type,
            before.type_identities_fact,
            after.type_identities_fact,
        ) or slots.resolved_change((VARIABLE_SLOT, symbol), before.type, after.type)
        if pair is not None:
            yield make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=symbol,
                name=before.name,
                old=pair[0],
                new=pair[1],
                entity_id=before.entity_id or after.entity_id,
            )


def _own_shapes(before: RecordType, member: str, after: RecordType) -> bool:
    """Whether both sides kept what the unnamed type of *member* declares: that
    comparison knows an added member from a moved one."""
    return member in (before.embedded_aggregates or {}) and member in (
        after.embedded_aggregates or {}
    )


def _field_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    old_types, new_types = surface_type_maps(old, new)
    for before in old_types.values():
        after = lookup_matched_type(old_types, new_types, before)
        if after is None:
            continue
        fields = {field.name: field for field in after.fields}
        for field in before.fields:
            peer = fields.get(field.name)
            if peer is None:
                continue
            if _own_shapes(before, field.name, after):
                continue
            pair = identity_change(
                field.type,
                peer.type,
                field.type_identities_fact,
                peer.type_identities_fact,
            ) or slots.resolved_change(
                (FIELD_SLOT, before.qualified_name or before.name, field.name),
                field.type,
                peer.type,
            )
            if pair is not None:
                yield make_change(
                    ChangeKind.UNION_FIELD_TYPE_CHANGED
                    if before.is_union
                    else ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                    symbol=before.name,
                    name=before.name,
                    detail=field.name,
                    field_name=field.name,
                    old=pair[0],
                    new=pair[1],
                    qualified_name=after.qualified_name or before.qualified_name,
                    entity_id=before.entity_id or after.entity_id,
                )
