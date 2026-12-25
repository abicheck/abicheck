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
from collections.abc import Callable, Iterator
from functools import partial

from ..detector_registry import registry
from ..diff_helpers import lookup_matched_type, make_change
from ..diff_types_surface import surface_type_maps
from ..model import AbiSnapshot, Fact
from ..model.aggregate_spelling import parse_aggregate
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.entities import EmbeddedAggregate, RecordType
from ..model.qualified_name_split import skip_template_arguments
from ..model.resolved_type import (
    FIELD_SLOT,
    RETURN_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
    spells_unnamed_record,
    typedef_of_slot,
)
from ..model.return_evidence import contextual_return_spelling
from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)
from ..name_classification import canonicalize_type_name
from .alias_alignment import alias_alignment_changes
from .alias_tags import alias_tag_changes
from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .implicit_member_surface import (
    is_same_implicit_transfer,
    is_unexported_implicit_member,
)
from .named_inline_members import respelled_members
from .parameter_spellings import enum_parameter_spellings
from .public_surface import (
    reconciled_function_surfaces,
    reconciled_variable_surfaces,
)
from .same_type_slots import ResolvedSlots, written_alias
from .template_surface import strip_template_args
from .unnamed_layout import canonical_record_text, is_record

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
    if any(
        re.search(rf"\b{re.escape(leaf)}(?!\w)", t) is None
        for t in (old_type, new_type)
    ):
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
        *_alias_changes(old, new, slots),
        *alias_alignment_changes(old, new),
        *alias_tag_changes(old, new),
    ]


def _unnamed_target_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    """An alias of a pointer to, or array of, a record that has no other name:
    its members are part of the alias, and nothing else compares them."""
    if not slots.one_producer:
        return
    for key in sorted(slots.old.keys() & slots.new.keys()):
        before, after = slots.old[key], slots.new[key]
        if (
            (name := typedef_of_slot(key)) is not None
            and canonical_record_text(before) != canonical_record_text(after)
            and spells_unnamed_record(before)
            and spells_unnamed_record(after)
        ):
            if is_record(before) and all(
                (record := side.type_by_name(name)) is not None and record.fields
                for side in (old, new)
            ):
                continue  # The alias is the record's name: its own diff decides.
            written = written_alias(name, old), written_alias(name, new)
            if written[0] != written[1]:
                # The spelling comparison reports what the members say.
                read = [parse_aggregate(text or "") for text in written]
                if (
                    read[0] is None
                    or read[1] is None
                    or read[0][1] != read[1][1]
                    or not slots.record_beyond_members(key, read[0][0], read[1][0])
                ):
                    continue
            yield make_change(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                symbol=name,
                name=name,
                old=before,
                new=after,
            )


def _alias_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    """An alias whose one written target now names another type, such as
    ``typedef S *SP;`` once an inline namespace offers another ``S``. A slot
    that is written through the alias is not reported beside it."""
    if not old.from_headers or not new.from_headers:
        return
    for key in sorted(slots.old.keys() & slots.new.keys()):
        if (name := typedef_of_slot(key)) is None or not slots.retargeted(key):
            continue
        before, after = (
            side.declarations.typedefs_qualified.get(name) for side in (old, new)
        )
        if before is None or after is None:
            continue
        if any(spells_unnamed_record(side[key]) for side in (slots.old, slots.new)):
            continue
        if pair := slots.resolved_change((TYPEDEF_SLOT, name), before, after):
            yield make_change(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                symbol=name,
                name=name,
                old=pair[0],
                new=pair[1],
            )


def _enum_names(snap: AbiSnapshot) -> frozenset[str]:
    """The enums the signature comparison resolves: those headers declare."""
    if not snap.from_headers:
        return frozenset()
    return frozenset(
        e.qualified_name or e.name for e in snap.declarations.enums if e.name
    )


def _transfers_an_unnamed_record(
    symbol: str, before: Function, after: Function, slots: ResolvedSlots
) -> bool:
    """Whether *symbol* is the implicit copy or move of a class without a name.

    Its own type spells the members of that class, and the field, variable or
    alias that declares the class reports what became of them."""
    key = slot_key(parameter_slot(0), symbol)
    return all(
        is_unexported_implicit_member(function)
        and is_record(table.get(key, "").rstrip("&").removesuffix(" const"))
        for function, table in ((before, slots.old), (after, slots.new))
    )


def _function_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    old_enums, new_enums = _enum_names(old), _enum_names(new)
    for symbol, before, after in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new)
    ):
        if slots.pairs_two_versions(symbol) or _transfers_an_unnamed_record(
            symbol, before, after, slots
        ):
            continue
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
        slot = VARIABLE_SLOT, symbol
        shapes = before.embedded_aggregate, after.embedded_aggregate
        if shapes[0] is not None and shapes[1] is not None:
            pair = slots.record_beyond_members(slot_key(*slot), shapes[0], shapes[1])
        else:
            pair = identity_change(
                before.type,
                after.type,
                before.type_identities_fact,
                after.type_identities_fact,
            ) or slots.resolved_change(slot, before.type, after.type)
        if pair is not None:
            yield make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=symbol,
                name=before.name,
                old=pair[0],
                new=pair[1],
                entity_id=before.entity_id or after.entity_id,
            )


def _own_shapes(
    before: RecordType, member: str, after: RecordType
) -> tuple[EmbeddedAggregate, EmbeddedAggregate] | None:
    """What the unnamed type of *member* declares, where both sides kept it:
    that comparison knows an added member from a moved one."""
    old = (before.embedded_aggregates or {}).get(member)
    new = (after.embedded_aggregates or {}).get(member)
    return None if old is None or new is None else (old, new)


def _member_respelled(
    respelled: Callable[[str, str], bool], record: str, member: str, path: str
) -> bool:
    return respelled(record, f"{member}.{path}")


def _field_changes(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> Iterator[Change]:
    old_types, new_types = surface_type_maps(old, new)
    respelled = respelled_members(old, new)
    for before in old_types.values():
        after = lookup_matched_type(old_types, new_types, before)
        if after is None:
            continue
        fields = {field.name: field for field in after.fields}
        for field in before.fields:
            peer = fields.get(field.name)
            if peer is None:
                continue
            slot = FIELD_SLOT, before.qualified_name or before.name, field.name
            shapes = _own_shapes(before, field.name, after)
            pair = (
                slots.record_beyond_members(
                    slot_key(*slot),
                    *shapes,
                    partial(_member_respelled, respelled, *slot[1:]),
                )
                if shapes is not None
                else identity_change(
                    field.type,
                    peer.type,
                    field.type_identities_fact,
                    peer.type_identities_fact,
                )
                or slots.resolved_change(slot, field.type, peer.type)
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
