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
from ..model import AbiSnapshot, Fact, Param, TypeField, Variable
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.return_evidence import contextual_return_spelling
from ..model.specialization_spelling import split_top_level
from ..model.synthetic_key import synthetic_ctor_owner
from ..name_classification import canonicalize_type_name
from .alias_meaning import AliasMeanings, Meaning
from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .injected_class_parameter import names_own_class
from .parameter_spellings import enum_parameter_spellings
from .public_surface import (
    reconciled_function_surfaces,
    reconciled_variable_surfaces,
)
from .short_names import RenamedTypes

__all__ = ["identity_change"]

_Identities = Fact[tuple[str, ...]] | None
_Pair = tuple[str, str] | None


def identity_change(
    old_type: str,
    new_type: str,
    old: _Identities,
    new: _Identities,
    renamed: RenamedTypes | None = None,
) -> tuple[str, str] | None:
    """The two spellings, qualified, when equal spellings name two types.

    A type *renamed* proves alike under its new name is not another one."""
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
    old_path, new_path = split_top_level(before, "::"), split_top_level(after, "::")
    leaf = old_path[-1]
    if leaf != new_path[-1] or [*map(canonicalize_type_name, old_path)] == [
        *map(canonicalize_type_name, new_path)
    ]:
        return None
    if leaf not in old_type or leaf not in new_type:
        return None  # spelled through an alias, which keeps its own meaning
    if renamed is not None and renamed.one_type(before, after):
        return None
    named = re.compile(rf"(?:\w+::)*{re.escape(leaf)}(?!\w)")
    return (
        named.sub(lambda _: before, old_type, count=1),
        named.sub(lambda _: after, new_type, count=1),
    )


def _named(old: _Identities, new: _Identities) -> list[tuple[str, str]]:
    if old is None or new is None or not old.is_present or not new.is_present:
        return []
    return list(zip(old.value or (), new.value or ()))


@registry.detector("type_identities")
def diff_type_identities(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.from_headers != new.from_headers:
        return []
    aliases = AliasMeanings(old, new)
    return [
        *_function_changes(old, new, aliases),
        *_variable_changes(old, new, aliases),
        *_field_changes(old, new, aliases),
    ]


def _changed(old: Meaning, new: Meaning, aliases: AliasMeanings) -> _Pair:
    """Both types when equal spellings name two, through an alias or not."""
    if old == new:
        return None
    return identity_change(
        old.spelling, new.spelling, old.identities, new.identities, aliases.renamed
    ) or aliases.change(old, new)


def _slot(value: Param | Variable | TypeField) -> Meaning:
    return Meaning(value.type, value.type_identities_fact, value.type_abi_fact)


def _enum_names(snap: AbiSnapshot) -> frozenset[str]:
    """The enums the signature comparison resolves: those headers declare."""
    if not snap.from_headers:
        return frozenset()
    return frozenset(
        e.qualified_name or e.name for e in snap.declarations.enums if e.name
    )


def _function_changes(
    old: AbiSnapshot, new: AbiSnapshot, aliases: AliasMeanings
) -> Iterator[Change]:
    old_enums, new_enums = _enum_names(old), _enum_names(new)
    for symbol, before, after in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new), (old, new)
    ):
        entity_id = before.entity_id or after.entity_id
        returned = _changed(*aliases.looked_up(before, after), aliases)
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
        # A C++ symbol spells its parameters: another type is another symbol,
        # and only the pairing of a lone constructor joins two of those.
        if symbol.startswith("_Z") and before.mangled == after.mangled:
            continue
        # A caller compiles such a constructor itself, and the lookup of its
        # class by the short name is compared as a name (``short_names``).
        named = [
            pair
            for p, q in zip(before.params, after.params, strict=True)
            for pair in _named(p.type_identities_fact, q.type_identities_fact)
        ]
        if (
            named
            and synthetic_ctor_owner(symbol) is not None
            and all(aliases.renamed.respelled(*pair) for pair in named)
        ):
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
            _changed(_slot(p), _slot(q), aliases)
            for p, q in zip(before.params, after.params, strict=True)
        ]
        if len(pairs) == 1 and pairs[0]:
            old_name, new_name = pairs[0]
            if names_own_class(symbol, (old_name,), (new_name,)):
                continue
        if any(pairs):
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
    old: AbiSnapshot, new: AbiSnapshot, aliases: AliasMeanings
) -> Iterator[Change]:
    old_variables, new_variables = reconciled_variable_surfaces(old, new)
    for symbol in sorted(old_variables.keys() & new_variables.keys()):
        before, after = old_variables[symbol], new_variables[symbol]
        pair = _changed(_slot(before), _slot(after), aliases)
        if pair is not None:
            yield make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=symbol,
                name=before.name,
                old=pair[0],
                new=pair[1],
                entity_id=before.entity_id or after.entity_id,
            )


def _field_changes(
    old: AbiSnapshot, new: AbiSnapshot, aliases: AliasMeanings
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
            pair = _changed(_slot(field), _slot(peer), aliases)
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
