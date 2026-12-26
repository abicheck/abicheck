# SPDX-License-Identifier: Apache-2.0
"""Whether a moved class or template kept its whole source contract.

``compare/retained_names`` accepts a move when the old name still reaches the
entity. That is proof only when everything a caller may do through the name is
unchanged: copy it, derive from it, name its member types, instantiate it with
the same arguments. Fields and bases are not enough, because ``final``, a
deleted copy constructor or a new template parameter changes neither.

A template is compared by the detectors that compare one which did not move:
the rows of the new template are restated in the names of the old one, and any
finding between the two refuses the move.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.concept_constraint import (
    REF_ATOM_PREFIX,
    conjunctive_atoms,
    ref_atom_body,
    split_table_key,
)
from ..model.fact import replace_with_fact_sync
from ..model.mangled_name import itanium_scope_components, msvc_scope_components
from ..model.resolved_type import FIELD_SLOT, slot_key, spells_unnamed_record
from ..model.source_name_table import family_rows
from ..model.template_default_table import split_template_default_key
from .concept_bodies import concept_atoms, expand_concepts
from .constant_variables import lost_constant_expression
from .declared_scopes import function_name
from .implicit_member_offers import ROW_NAME
from .implicit_member_surface import offered_operation
from .offered_names import OfferedNames
from .special_members import SERVED_BY
from .template_class_patterns import PatternSide, class_pattern_changes
from .template_head_losses import head_loss, template_head_changes
from .template_signature import TemplateSignature, accepts_every_call

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.entities import RecordType
    from ..model.fact import Fact
    from .declared_scopes import ScopeLookup

__all__ = ["RetainedContract", "base_accesses", "fact_values"]

#: How a ``SPECIAL_MEMBERS`` row says that a client may use the operation.
_USABLE = frozenset({"declared", "defaulted", "implicit"})
_ACCESS = {"": 0, "protected": 1, "private": 2}
#: A member of a resolved record text, before its type.
_MEMBER_NAME = re.compile(r"([{;])(\w*)::")
#: The rows that state a class template's own pattern and its members'.
_CLASS_ROWS = (
    keys.TEMPLATE_CLASS,
    keys.PATTERN_FACTS,
    keys.TEMPLATE_SPECIALIZATION,
    keys.TYPED_HEAD + "class ",
    keys.TYPED_HEAD + "alias ",
    keys.TYPED_HEAD + "variable ",
)


class _Types(Protocol):
    """What ``retained_names`` answers about two types' identity."""

    old: ScopeLookup
    new: ScopeLookup
    by_name: bool

    def same_type(self, name: str, target: str) -> bool: ...

    def same_function(
        self, before: Function, after: Function, old_in: str, new_in: str
    ) -> bool: ...

    def same_spelling(
        self, before: str, after: str, old_in: str, new_in: str
    ) -> bool: ...


def _within(name: str, subject: str) -> bool:
    """Whether *subject* is *name*, a member of it or an instance of it."""
    rest = subject.removeprefix(name)
    return subject.startswith(name) and (not rest or rest[0] in ":<(")


class RetainedContract:
    """The facts of two snapshots beside the ones ``ScopeLookup`` indexes."""

    def __init__(
        self, sides: _Types, old: AbiSnapshot, new: AbiSnapshot, *, layout: bool = True
    ) -> None:
        self.sides = sides
        #: Whether an object of one side has to be one of the other as well.
        self.layout = layout
        self.offers = OfferedNames(sides)
        self.functions = old.function_map, new.function_map
        self._slots = old.resolved_slot_types or {}, new.resolved_slot_types or {}
        self.defaults = old.cxx_template_defaults, new.cxx_template_defaults
        self.constraints = old.cxx_concept_constraints, new.cxx_concept_constraints
        #: Each side's concepts by transparent name.
        self._concepts = tuple(
            {side.transparent(name): atoms for name, atoms in bodies.items()}
            for side, bodies in (
                (sides.old, concept_atoms(self.constraints[0] or {})),
                (sides.new, concept_atoms(self.constraints[1] or {})),
            )
        )
        self._rows: tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]] = (
            {},
            {},
        )

    def family(self, side: int, family: str) -> Mapping[str, str]:
        """One family's rows by transparent name."""
        if family not in self._rows[side]:
            lookup = (self.sides.old, self.sides.new)[side]
            self._rows[side][family] = {
                lookup.transparent(name): value
                for name, value in family_rows(lookup.table, family).items()
            }
        return self._rows[side][family]

    def _pair(self, family: str, name: str, target: str) -> tuple[Any, Any]:
        before = self.family(0, family).get(name)
        after = self.family(1, family).get(target)
        return _decoded(before), _decoded(after)

    def same_evaluation(self, name: str, target: str) -> bool:
        """Whether a constant expression that read the variable still may."""
        return not lost_constant_expression(
            self.family(0, keys.CONSTANT_VARIABLE).get(name),
            self.family(1, keys.CONSTANT_VARIABLE).get(target),
            self.sides.new.enums,
        )

    def same_concept(self, name: str, target: str) -> bool:
        before, after = self._concepts[0].get(name), self._concepts[1].get(target)
        if before is None or after is None:
            return self.sides.old.concepts[name] == self.sides.new.concepts[target]
        return before == after

    def constraint_atoms(self, atoms: frozenset[str], side: int) -> frozenset[str]:
        """*atoms* with every concept replaced by its definition, so that a
        concept that moved along is the same requirement."""
        lookup = (self.sides.old, self.sides.new)[side]
        found = set()
        for atom in atoms:
            concept, _, arguments = (ref_atom_body(atom) or "").rpartition("@")
            name = lookup.transparent(concept)
            if not concept or name not in lookup.concepts:
                found.add(atom)
            elif self._concepts[side].get(name) is None:
                found.add(f"{lookup.concepts[name]}@{arguments}")
            else:
                found |= expand_concepts(
                    frozenset({f"{REF_ATOM_PREFIX}{name}@{arguments}"}),
                    self._concepts[side],
                )
        return frozenset(found)

    # -- a class that is not a template

    def same_record(
        self, name: str, target: str, before: RecordType, after: RecordType
    ) -> bool:
        if (
            (before.kind == "union") != (after.kind == "union")
            or before.is_opaque != after.is_opaque
            or before.is_template_pattern != after.is_template_pattern
            or _access_list(before) != _access_list(after)
            or (self.layout and not self._same_layout(before, after))
        ):
            return False
        for old_fact, new_fact in (
            (before.bases_fact, after.bases_fact),
            (before.virtual_bases_fact, after.virtual_bases_fact),
        ):
            old_bases, new_bases = fact_values(old_fact), fact_values(new_fact)
            if old_bases is None or new_bases is None:
                return False
            if len(old_bases) != len(new_bases) or not all(
                self.sides.same_spelling(o, n, name, target)
                for o, n in zip(old_bases, new_bases)
            ):
                return False
        old_fields, new_fields = (
            [f for f in record.fields if self.layout or f.access.value != "private"]
            for record in (before, after)
        )
        # A new member behind the others leaves every use of them alone.
        return self._same_class(name, target, before, after) and (
            len(old_fields) <= len(new_fields)
            and all(
                o.name == n.name
                and o.access == n.access
                and o.is_const == n.is_const
                and o.is_volatile == n.is_volatile
                and o.is_mutable == n.is_mutable
                and self.sides.same_spelling(o.type, n.type, name, target)
                and self._same_unnamed(before, after, o.name)
                for o, n in zip(old_fields, new_fields)
            )
        )

    def _same_layout(self, before: RecordType, after: RecordType) -> bool:
        """Whether both sides read an object of the class the same way."""
        if self.sides.by_name and None in (before.size_bits, after.size_bits):
            # Clang lays out only what a header uses. An unmeasured version
            # proves another layout by its members alone.
            return len(before.fields) == len(after.fields) and self._same_slots(
                before, after
            )
        traits = [
            (before.is_standard_layout, after.is_standard_layout),
            (before.is_trivially_copyable, after.is_trivially_copyable),
            (before.trivial_for_calls, after.trivial_for_calls),
        ]
        return (
            before.size_bits == after.size_bits
            and before.alignment_bits == after.alignment_bits
            and len(before.fields) == len(after.fields)
            and all(
                (o.offset_bits, o.bitfield_bits) == (n.offset_bits, n.bitfield_bits)
                for o, n in zip(before.fields, after.fields)
            )
            and not any(o != n and None not in (o, n) for o, n in traits)
            and self._same_slots(before, after)
        )

    def same_table(self, before: RecordType, after: RecordType) -> bool:
        """:meth:`_same_slots` for built code: ``final`` takes a function from
        those who override it, and moves no slot."""
        was, now = fact_values(before.vtable_fact), fact_values(after.vtable_fact)
        if was is None or now is None or len(was) != len(now):
            return False
        return all(
            self._same_slot(slot, peer, ignore_final=True)
            for slot, peer in zip(was, now, strict=True)
        )

    def _same_slots(self, before: RecordType, after: RecordType) -> bool:
        """Whether each virtual function kept its place in the vtable."""
        was, now = fact_values(before.vtable_fact), fact_values(after.vtable_fact)
        if was is None or now is None:
            return was is now
        return len(was) == len(now) and all(map(self._same_slot, was, now))

    def _same_slot(
        self, before: str, after: str, *, ignore_final: bool = False
    ) -> bool:
        old, new = self.functions[0].get(before), self.functions[1].get(after)
        if _leaf(before) != _leaf(after) or old is None or new is None:
            return _leaf(before) == _leaf(after)
        if ignore_final:
            new = replace_with_fact_sync(new, is_final=old.is_final)
        scopes = (
            side.transparent(function_name(function)).rpartition("::")[0]
            for side, function in ((self.sides.old, old), (self.sides.new, new))
        )
        return self.sides.same_function(old, new, *scopes)

    def _same_class(
        self, name: str, target: str, before: RecordType, after: RecordType
    ) -> bool:
        """Whether what *before* offers beyond its bases and fields is there."""
        return (
            not (after.is_final and not before.is_final)
            and self._same_operations(name, target)
            and self._same_initialization(name, target)
            and self._same_member_types(name, target)
            and self.offers.same_offers(name, target)
        )

    def _same_unnamed(self, before: RecordType, after: RecordType, member: str) -> bool:
        """Whether a member whose type has no name declares the same record."""
        texts = [
            side.get(slot_key(FIELD_SLOT, record.qualified_name or record.name, member))
            for side, record in zip(self._slots, (before, after))
        ]
        if texts[0] is None or texts[1] is None:
            return texts[0] == texts[1]
        if not any(spells_unnamed_record(text or "") for text in texts):
            return True
        # ``{z::a::T;}`` is a member ``z`` of type ``a::T``.
        old, new = (_MEMBER_NAME.sub(r"\1 \2 : ", text or "") for text in texts)
        return self.sides.same_spelling(old, new, "", "")

    def _same_operations(self, name: str, target: str) -> bool:
        """Whether a caller can still create, copy and destroy the class."""
        was, now = self._pair(keys.SPECIAL_MEMBERS, name, target)
        if was is None or now is None:
            was = self._recorded_operations(name, 0)
            now = self._recorded_operations(target, 1)
        return all(
            now.get(operation) in _USABLE
            # Neither side settles it, and the bases and fields are the same.
            or (how in ("unknown", "defaulted") and now.get(operation) == "unknown")
            # A copy still serves whatever was moved.
            or now.get(SERVED_BY.get(operation, "")) in _USABLE
            for operation, how in was.items()
        )

    def _recorded_operations(self, name: str, side: int) -> dict[str, str]:
        """The operations by function: CastXML records the implicit ones."""
        lookup = (self.sides.old, self.sides.new)[side]
        found = {}
        for leaf in ("{ctor}", "{dtor}", "operator="):
            for function in lookup.functions.get(f"{name}::{leaf}", ()):
                operation = offered_operation(function.mangled, function)
                if operation is not None and not function.is_deleted:
                    found[ROW_NAME[operation[1:]]] = "declared"
        return found

    def _same_initialization(self, name: str, target: str) -> bool:
        """Whether an aggregate is still one, with the same members."""
        was, now = self._pair(keys.AGGREGATE, name, target)
        members = (was or {}).get("members")
        if members is None:
            return True
        current = (now or {}).get("members")
        return (
            current is not None
            and (
                len(current) == len(members)
                or (not self.layout and len(current) > len(members))
            )
            and all(
                self.sides.same_spelling(o, n, name, target)
                for o, n in zip(members, current)
            )
        )

    def _same_member_types(self, name: str, target: str) -> bool:
        """Whether every member type a caller could name is the same type."""
        old, new = self.sides.old, self.sides.new
        hidden = [self.family(i, keys.NONPUBLIC_TYPE) for i in (0, 1)]
        for member in _member_types(name, old):
            now = f"{target}::{member.rpartition('::')[2]}"
            was_hidden = _ACCESS.get(hidden[0].get(member, ""), 0)
            if was_hidden == _ACCESS["private"]:
                continue
            if _ACCESS.get(hidden[1].get(now, ""), 0) > was_hidden:
                return False
            if not self._same_member_type(member, now, name, target, old, new):
                return False
        return True

    def _same_member_type(
        self,
        member: str,
        now: str,
        name: str,
        target: str,
        old: ScopeLookup,
        new: ScopeLookup,
    ) -> bool:
        aliased = old.typedefs.get(member)
        if aliased is not None:
            current = new.typedefs.get(now)
            return current is not None and self.sides.same_spelling(
                aliased, current, name, target
            )
        if member in old.template_aliases:
            return now in new.template_aliases and self.sides.same_spelling(
                old.template_aliases[member], new.template_aliases[now], name, target
            )
        return self.sides.same_type(member, now)

    # -- a template

    def same_template(self, name: str, target: str) -> bool:
        """Whether every argument list, member and constraint of a class
        template is still what it was."""
        pair = _TemplatePair(self, name, target, name, target)
        before, after = pair.restated()
        return (
            before.keys() <= after.keys()
            and all(
                not self.layout and self._appended(change)
                for change in class_pattern_changes(
                    PatternSide(before, {}, lambda _: False),
                    PatternSide(after, {}, lambda _: False),
                    lambda _: False,
                )
            )
            and not any(template_head_changes(before, after, pair.accepts))
            # A mandatory parameter of a class template has another detector.
            and not any(
                head_loss(_decoded(before[key]), _decoded(after[key]))
                for key in before
                if key.startswith(keys.TYPED_HEAD)
            )
            and pair.same_parameters()
            and self.offers.same_offers(name, target)
        )

    @staticmethod
    def _appended(change: Change) -> bool:
        """Whether a class template only got data members behind the others."""
        return change.kind is ChangeKind.TYPE_FIELD_ADDED and (
            f"{change.new_value}; ".startswith(f"{change.old_value or ''}; ")
            or not change.old_value
        )

    def same_function_template(self, name: str, target: str) -> bool:
        """Whether a function template takes the argument lists it took, and is
        still usable in a constant expression."""
        pair = self._declared(name, target)
        return (
            not self.offers.gained_deleted(name, target)
            and pair.same_head("function")
            and pair.same_evaluation()
            and pair.same_parameters()
        )

    def same_alias_template(self, name: str, target: str) -> bool:
        """Whether an alias or variable template takes the argument lists it
        took."""
        pair = self._declared(name, target)
        return (
            pair.same_head("alias")
            and pair.same_head("variable")
            and pair.same_specializations()
            and pair.same_parameters()
        )

    def _declared(self, name: str, target: str) -> _TemplatePair:
        scopes = name.rpartition("::")[0], target.rpartition("::")[0]
        return _TemplatePair(self, name, target, *scopes)


@dataclass(frozen=True)
class _TemplatePair:
    """The old template *name* beside the new *target*, each of whose rows
    writes its types as seen from *old_in* and *new_in*."""

    contract: RetainedContract
    name: str
    target: str
    old_in: str
    new_in: str

    def restated(self) -> tuple[dict[str, str], dict[str, str]]:
        """Both class templates' rows, the new ones in the names of the old."""
        old: dict[str, str] = {}
        new: dict[str, str] = {}
        for family in _CLASS_ROWS:
            before, after = (self.contract.family(i, family) for i in (0, 1))
            members = {
                k.removeprefix(self.name): k for k in before if _within(self.name, k)
            }
            old.update({family + k: before[k] for k in members.values()})
            for key, value in after.items():
                if not _within(self.target, key):
                    continue
                rest = key.removeprefix(self.target)
                peer = next((m for m in members if self._same_text(m, rest)), None)
                if peer is None:
                    new[family + self.name + rest] = value
                else:
                    written = members[peer]
                    new[family + written] = self._restate(before[written], value)
        return old, new

    def _restate(self, before: str, after: str) -> str:
        """The new row with each type spelled as the old row spells it."""
        if before == after or not before or not after:
            return after
        aligned = self._align(json.loads(before), json.loads(after))
        return before if aligned == json.loads(before) else json.dumps(aligned)

    def _align(self, before: Any, after: Any) -> Any:
        if isinstance(before, str) and isinstance(after, str):
            return before if self._same_text(before, after) else after
        if isinstance(before, dict) and isinstance(after, dict):
            aligned = {}
            for key, value in after.items():
                peer = key
                if key not in before:
                    peer = next((k for k in before if self._same_text(k, key)), key)
                aligned[peer] = (
                    self._align(before[peer], value) if peer in before else value
                )
            return aligned
        if isinstance(before, list) and isinstance(after, list):
            return [self._align_item(before, i, item) for i, item in enumerate(after)]
        return after

    def _align_item(self, before: list[Any], index: int, item: Any) -> Any:
        """*item* as the old list writes it; an added overload moves the rest."""
        peers = [*before[index : index + 1], *before]
        aligned = [self._align(peer, item) for peer in peers]
        for peer, candidate in zip(peers, aligned):
            if candidate == peer:
                return candidate
        return aligned[0] if index < len(before) else item

    def _same_text(self, before: str, after: str) -> bool:
        if before == after:
            return True
        if before.startswith("[{") and after.startswith("[{"):
            # The nested head of a template template parameter.
            return self._restate(before, after) == before
        return self.contract.sides.same_spelling(
            before, after, self.old_in, self.new_in
        )

    def accepts(self, old: TemplateSignature, new: TemplateSignature) -> bool:
        return accepts_every_call(old, new, self._same_text)

    def same_head(self, kind: str) -> bool:
        family = f"{keys.TYPED_HEAD}{kind} "
        before, after = self._rows(family)
        if before is None:
            return True
        key = family + self.name
        return after is not None and not any(
            template_head_changes(
                {key: before}, {key: self._restate(before, after)}, self.accepts
            )
        )

    def _rows(self, family: str) -> tuple[str | None, str | None]:
        return (
            self.contract.family(0, family).get(self.name),
            self.contract.family(1, family).get(self.target),
        )

    def same_specializations(self) -> bool:
        """Whether a variable template has the same written specializations."""
        before, after = self._rows(keys.TEMPLATE_VARIABLE)
        return self._restate(before or "{}", after or "{}") == (before or "{}")

    def same_evaluation(self) -> bool:
        """Whether each ``constexpr`` or ``consteval`` overload still is."""
        rows = self._rows(keys.TEMPLATE_EVALUATION)
        was, now = _decoded(rows[0]) or [], _decoded(rows[1]) or []
        before = {(tuple(row[0]), *row[1:]) for row in was}
        aligned = (self._align_item(was, i, row) for i, row in enumerate(now))
        after = {(tuple(row[0]), *row[1:]) for row in aligned}
        return before <= after and not any(
            row[2] == "consteval" for row in after - before
        )

    def same_parameters(self) -> bool:
        return self._same_defaults() and self._same_constraints()

    def _same_subject(self, before: str, after: str) -> bool:
        """Whether two table keys name one member or overload of the pair."""
        was = self.contract.sides.old.transparent(before)
        now = self.contract.sides.new.transparent(after)
        return (
            _within(self.name, was)
            and _within(self.target, now)
            and self._same_text(
                was.removeprefix(self.name), now.removeprefix(self.target)
            )
        )

    def _same_defaults(self) -> bool:
        """Whether each template parameter that had a default has the same."""
        before, after = self.contract.defaults
        if before is None or after is None:
            return before is None
        for key, was in before.items():
            family, subject = split_template_default_key(key)
            if family is None or not _within(
                self.name, self.contract.sides.old.transparent(subject)
            ):
                continue
            rows = [
                value
                for (kind, other), value in (
                    (split_template_default_key(k), v) for k, v in after.items()
                )
                if kind == family and self._same_subject(subject, other)
            ]
            now = rows[0] if rows else None
            if was is None or now is None or len(now) < len(was):
                return False
            if not all(
                o is None or (n is not None and self._same_text(o, n))
                for o, n in zip(was, now)
            ):
                return False
        return True

    def _same_constraints(self) -> bool:
        """Whether no argument list has to meet another ``requires``."""
        before, after = (
            self._constraints(side, name)
            for side, name in enumerate((self.name, self.target))
        )
        return all(
            any(
                kind == other and self._same_subject(subject, peer) and was == now
                for (kind, subject), was in before.items()
            )
            for (other, peer), now in after.items()
            if now
        )

    def _constraints(self, side: int, name: str) -> dict[tuple[str, str], object]:
        """*name*'s constraints: atoms, or the whole text of an opaque one."""
        contract = self.contract
        lookup = (contract.sides.old, contract.sides.new)[side]
        found: dict[tuple[str, str], object] = {}
        for key, value in (contract.constraints[side] or {}).items():
            kind, subject = split_table_key(key)
            if kind in (None, "static_assert") or not _within(
                name, lookup.transparent(subject)
            ):
                continue
            atoms = conjunctive_atoms(value)
            found[str(kind), subject] = (
                value if atoms is None else contract.constraint_atoms(atoms, side)
            )
        return found


def base_accesses(record: RecordType) -> dict[str, str] | None:
    """Each direct base's access, by its spelling; ``None`` when unknown."""
    fact = record.base_access_fact
    return fact.value if fact.is_present else None


def fact_values(fact: Fact[list[str]] | None) -> list[str] | None:
    return fact.value if fact is not None and fact.is_present else None


def _leaf(symbol: str) -> str:
    """The function a vtable slot names, without its class."""
    scope = itanium_scope_components(symbol) or msvc_scope_components(symbol)
    leaf = scope[-1] if scope else symbol.rpartition("::")[2]
    return "~" if leaf == "{dtor}" or leaf.startswith("~") else leaf


def _access_list(record: RecordType) -> list[str] | None:
    """The access of each base in order, since a moved base has a new name."""
    accesses = base_accesses(record)
    if accesses is None:
        return None
    bases = fact_values(record.bases_fact), fact_values(record.virtual_bases_fact)
    return [accesses.get(base, "") for names in bases for base in names or ()]


def _decoded(row: str | None) -> Any:
    return None if row is None else json.loads(row)


def _member_types(name: str, side: ScopeLookup) -> Iterator[str]:
    prefix = f"{name}::"
    for names in (
        side.types,
        side.enums,
        side.typedefs,
        side.template_classes,
        side.template_aliases,
    ):
        for member in names:
            if member.startswith(prefix) and "::" not in member[len(prefix) :]:
                yield member
