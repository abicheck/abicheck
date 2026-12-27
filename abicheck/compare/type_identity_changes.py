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
from ..model import (
    AbiSnapshot,
    Fact,
    Param,
    TypeField,
    Variable,
    source_name_table as keys,
)
from ..model.aggregate_spelling import UNNAMED_ENUM, parse_aggregate
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.entities import EmbeddedAggregate, RecordType
from ..model.qualified_name_split import skip_template_arguments
from ..model.resolved_type import (
    FIELD_SLOT,
    RETURN_SLOT,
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
from ..model.synthetic_key import synthetic_ctor_owner
from ..model.type_identifiers import IDENT_RE
from ..name_classification import canonicalize_type_name
from .alias_alignment import alias_alignment_changes
from .alias_meaning import AliasMeanings, Meaning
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
from .short_names import RenamedTypes
from .template_surface import strip_template_args
from .unnamed_layout import canonical_record_text, is_record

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
    named = re.compile(rf"\b(?:\w+::)*{re.escape(leaf)}(?!\w)")
    if named.search(old_type) is None or named.search(new_type) is None:
        return None  # spelled through an alias, which keeps its own meaning
    if renamed is not None and renamed.one_type(before, after):
        return None
    return (
        named.sub(lambda _: before, old_type, count=1),
        named.sub(lambda _: after, new_type, count=1),
    )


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
    types = _SlotChanges(old, new)
    return [
        *_function_changes(old, new, types),
        *_variable_changes(old, new, types),
        *_field_changes(old, new, types),
        *_unnamed_target_changes(old, new, types.slots),
        *(
            make_change(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                symbol=name,
                name=name,
                old=before,
                new=after,
            )
            for name, (before, after) in types.retargeted_aliases.items()
        ),
        # The header tables state the attribute and what uses the alias
        # (``typedef_attributes``); debug information shows the alignment alone.
        *([] if _states_attributes(old, new) else alias_alignment_changes(old, new)),
        *alias_tag_changes(old, new),
    ]


def _states_attributes(*sides: AbiSnapshot) -> bool:
    return all(
        keys.TYPEDEF_ATTRIBUTES_MODELLED
        in keys.attribute_vocabulary(side.cxx_source_names or {})
        for side in sides
    )


def _one_template(before: str | None, after: str | None) -> bool:
    """Whether both name a specialization of one class template."""
    return (
        before is not None
        and after is not None
        and "<" in before
        and strip_template_args(before) == strip_template_args(after)
    )


def _only_renamed(before: str, after: str, renamed: RenamedTypes) -> bool:
    """Whether the two resolved texts differ in the names of types that kept
    the name a caller writes. What such a type changed is reported on it."""
    names = IDENT_RE.findall(before), IDENT_RE.findall(after)
    return IDENT_RE.sub("", before) == IDENT_RE.sub("", after) and all(
        a == b or renamed.one_type(a, b) for a, b in zip(*names, strict=True)
    )


class _SlotChanges:
    """Both types of a slot whose equal spellings name two.

    Three records of the producer answer: the record or enum the spelling names,
    the whole resolved type, and the size and encoding behind an alias."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self.slots = ResolvedSlots(old, new)
        self.aliases = AliasMeanings(old, new)
        self._enums = _enum_leaves(old) & _enum_leaves(new)
        self.retargeted_aliases = _retargeted_aliases(old, new, self.slots)
        # A member alias of a class template is graded as a source change, so
        # the slots written through it are still compared.
        self._reported = {
            name.rpartition("::")[2]
            for name in self.retargeted_aliases
            if "<" not in name
        }

    def changed(self, slot: tuple[str, ...], old: Meaning, new: Meaning) -> _Pair:
        """*slot* is the arguments of :func:`slot_key`."""
        renamed = self.aliases.renamed
        pair = identity_change(
            old.spelling, new.spelling, old.identities, new.identities, renamed
        )
        if pair is not None:
            return pair
        before, after = old.entity(), new.entity()
        if (
            before is not None
            and after is not None
            and before != after
            and renamed.one_type(before, after)
        ):
            return None
        pair = self.slots.resolved_change(slot, old.spelling, new.spelling)
        if pair is not None and _only_renamed(*pair, renamed):
            return None
        if pair is not None or old == new:
            return pair
        names = IDENT_RE.findall(old.spelling)
        if any(name.rpartition("::")[2] in self._reported for name in names):
            return None
        if self._names_one_enum(old.spelling):
            return None  # an edit of the enum is reported on it
        pair = self.aliases.change(old, new)
        if pair is not None and slot[0] == FIELD_SLOT and _one_template(before, after):
            # The alias is written the same and a default argument completes it
            # to another instance; its record measures what that lays out.
            return None
        return pair

    def _names_one_enum(self, spelling: str) -> bool:
        """Whether *spelling* names an enum both releases declare. Clang states
        its integer type and not which enum it is."""
        names = set(IDENT_RE.findall(spelling)) - {"const", "volatile", "enum"}
        return len(names) == 1 and names.pop().rpartition("::")[2] in self._enums


def _enum_leaves(snap: AbiSnapshot) -> set[str]:
    """The names that only an enum has in *snap*. ``typedef enum {...} E;`` gives
    the enum its one name, so it is no other meaning of ``E``."""
    declared = snap.declarations
    aliases = {
        name.rpartition("::")[2]
        for table in (declared.typedefs_qualified, declared.typedefs)
        for name, target in table.items()
        if target not in {UNNAMED_ENUM, f"enum {name}"}
    }
    return {e.name.rpartition("::")[2] for e in declared.enums if e.name} - aliases


def _slot(value: Param | Variable | TypeField) -> Meaning:
    return Meaning(value.type, value.type_identities_fact, value.type_abi_fact)


def _named(old: _Identities, new: _Identities) -> list[tuple[str, str]]:
    if old is None or new is None or not old.is_present or not new.is_present:
        return []
    return list(zip(old.value or (), new.value or ()))


def _retargeted_aliases(
    old: AbiSnapshot, new: AbiSnapshot, slots: ResolvedSlots
) -> dict[str, tuple[str, str]]:
    """Each alias whose one written target now names another type, such as
    ``typedef S *SP;`` once an inline namespace offers another ``S``. A slot
    that is written through the alias is not reported beside it."""
    if not old.from_headers or not new.from_headers:
        return {}
    found = {}
    for key in sorted(slots.old.keys() & slots.new.keys()):
        if (name := typedef_of_slot(key)) is None or not slots.retargeted(key):
            continue
        if any(spells_unnamed_record(side[key]) for side in (slots.old, slots.new)):
            continue
        if pair := slots.alias_change(name):
            found[name] = pair
    return found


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
    old: AbiSnapshot, new: AbiSnapshot, types: _SlotChanges
) -> Iterator[Change]:
    slots, aliases = types.slots, types.aliases
    old_enums, new_enums = _enum_names(old), _enum_names(new)
    for symbol, before, after in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new), (old, new)
    ):
        if slots.pairs_two_versions(symbol) or _transfers_an_unnamed_record(
            symbol, before, after, slots
        ):
            continue
        entity_id = before.entity_id or after.entity_id
        returned = types.changed(
            (RETURN_SLOT, symbol), *aliases.looked_up(before, after)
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
            types.changed((parameter_slot(i), symbol), _slot(p), _slot(q))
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
    old: AbiSnapshot, new: AbiSnapshot, types: _SlotChanges
) -> Iterator[Change]:
    old_variables, new_variables = reconciled_variable_surfaces(old, new)
    for symbol in sorted(old_variables.keys() & new_variables.keys()):
        before, after = old_variables[symbol], new_variables[symbol]
        slot = VARIABLE_SLOT, symbol
        shapes = before.embedded_aggregate, after.embedded_aggregate
        if shapes[0] is not None and shapes[1] is not None:
            pair = types.slots.record_beyond_members(
                slot_key(*slot), shapes[0], shapes[1]
            )
        else:
            pair = types.changed(slot, _slot(before), _slot(after))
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
    old: AbiSnapshot, new: AbiSnapshot, types: _SlotChanges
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
                types.slots.record_beyond_members(
                    slot_key(*slot),
                    *shapes,
                    partial(_member_respelled, respelled, *slot[1:]),
                )
                if shapes is not None
                else types.changed(slot, _slot(field), _slot(peer))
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
