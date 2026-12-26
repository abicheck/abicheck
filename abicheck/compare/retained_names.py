# SPDX-License-Identifier: Apache-2.0
"""Grade a header-only removal whose old name still names the same entity.

``namespace a { struct S; }`` moved to ``b`` with ``namespace a { using b::S; }``
left behind, or an inline method moved to a public base, removes a declaration
and no name: every caller of ``a::S`` or ``&B::f`` still compiles to the same
thing. The removal stays on record and is graded compatible, with the entity
the name now reaches as its reason.

Only a declaration without an export qualifies, since a moved export has a new
symbol. The entity reached must be equivalent (:class:`NameEquivalence`): a move
that also changes a layout, a value or a signature keeps its finding, and so
does a name that reaches nothing or more than one candidate. A function an
unqualified call found through its arguments must still be found that way.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.mangled_name import itanium_scope_components
from ..model.owner_recovery import is_mangled_identity
from ..model.resolved_type import is_tag_text
from ..model.semantic_ir_legacy_adapter import render_display_name_or_leaf
from ..model.surface_facts import is_binary_exported, is_export_confirmed_absent
from ..model.synthetic_key import synthetic_ctor_owner
from ..model.type_identifiers import IDENT_RE
from .declared_scopes import (
    batch_member_names,
    debug_scope_lookups,
    function_name,
    resolve_type,
    scope_lookup,
)
from .name_equivalence import NameEquivalence
from .retained_contract import base_accesses, fact_values
from .template_signature import decode_signatures
from .variable_names import qualified_variable_name

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.declarations import Function, Variable
    from ..model.identity import EntityId

__all__ = ["refine_retained_names"]

_REMOVALS = frozenset(
    {
        ChangeKind.TYPE_REMOVED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.VAR_REMOVED,
        ChangeKind.CONSTANT_REMOVED,
        ChangeKind.TYPEDEF_REMOVED,
        ChangeKind.HIDDEN_FRIEND_REMOVED,
        ChangeKind.CONCEPT_REMOVED,
    }
)
_RESPELLED = frozenset(
    {
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.TYPEDEF_BASE_CHANGED,
    }
)
#: What comparing a moved class with its new self reports beside the slots.
_PAIRED = frozenset({ChangeKind.TYPE_BASE_CHANGED, ChangeKind.TYPE_VTABLE_CHANGED})
_SIGNATURES = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
    }
)


#: The class around an unnamed record, in the symbol of that record's member.
_UNNAMED_MEMBER = re.compile(r"(_ZN.+?)Ut\d*_")


def _around_unnamed(function: Function) -> str | None:
    """``a::S`` of an implicit member of ``struct S { struct {} w; };``."""
    match = _UNNAMED_MEMBER.match(function.mangled)
    if match is None or not function.is_compiler_generated:
        return None
    return "::".join((itanium_scope_components(f"{match[1]}1xE") or [])[:-1])


class _Retained:
    def __init__(self, old: AbiSnapshot, new: AbiSnapshot, sides: NameEquivalence):
        self._sides = sides
        self._old, self._new = old, new
        self._old_functions = old.function_map
        self._new_functions = new.function_map
        self._by_name: dict[str, list[Function]] = {}
        self._types: dict[EntityId, str] = {}
        for record in old.declarations.types:
            if record.entity_id is not None:
                self._types[record.entity_id] = record.qualified_name or record.name
        for enum in old.declarations.enums:
            if enum.entity_id is not None:
                self._types[enum.entity_id] = enum.qualified_name or enum.name

    def target(self, change: Change) -> str | None:
        """What the removed name of *change* still names, or ``None``."""
        by_kind: dict[ChangeKind, Callable[[Change], str | None]] = {
            ChangeKind.TYPE_REMOVED: self._type,
            ChangeKind.TYPE_BASE_CHANGED: self._moved_type,
            ChangeKind.TYPE_VTABLE_CHANGED: self._moved_table,
            ChangeKind.INLINE_FUNCTION_REMOVED: self._function,
            ChangeKind.VAR_REMOVED: self._variable,
            ChangeKind.CONSTANT_REMOVED: self._constant,
            ChangeKind.TYPEDEF_REMOVED: self._typedef,
            ChangeKind.HIDDEN_FRIEND_REMOVED: self._function,
            ChangeKind.CONCEPT_REMOVED: lambda c: self._sides.concept_target(c.symbol),
        }
        return by_kind[change.kind](change)

    def _type(self, change: Change) -> str | None:
        if is_tag_text(change.old_value):
            return None  # ``enum T``: the alias left behind takes no ``enum``.
        return self._sides.type_target(self._type_name(change))

    def _type_name(self, change: Change) -> str:
        named = self._types.get(change.entity_id) if change.entity_id else None
        return named or change.qualified_name or change.symbol

    def _moved_type(self, change: Change) -> str | None:
        """As :meth:`_type`, for a class no declaration of its own name is left."""
        target = self._type(change)
        return None if target == change.symbol else target

    def _moved_table(self, change: Change) -> str | None:
        """Where a class went whose slots only spell another owner."""
        return self._sides.table_target(self._type_name(change))

    def _function(self, change: Change) -> str | None:
        function = self._old_functions.get(change.symbol)
        if function is None:
            return self._template_function(change.symbol)
        return self._reached_function(function)

    def _reached_function(self, function: Function) -> str | None:
        if is_binary_exported(function):
            return None
        written = function_name(function)
        if enclosing := _around_unnamed(function):
            return self._sides.type_target(enclosing)
        name = self._sides.old.transparent(written)
        owner = name.rpartition("::")[0]
        reached = (
            self._friends_of_arguments(function, name)
            if function.is_hidden_friend
            else self._sides.reached(written)
        )
        for target in sorted(reached):
            scope = target.rpartition("::")[0]
            for candidate in self._sides.new.functions.get(target, ()):
                if (
                    candidate.mangled != function.mangled
                    and self._sides.same_function(function, candidate, owner, scope)
                    and not self._sides.gains_deleted_overload(name, target)
                    and self._sides.keeps_argument_lookup(
                        name,
                        target,
                        [p.type for p in function.params],
                        [p.type for p in candidate.params],
                    )
                ):
                    return target
        return self._base_member(function, name)

    def _friends_of_arguments(self, function: Function, name: str) -> set[str]:
        """Where a call of the hidden friend *name* looks for it now: beside
        the classes its arguments moved to."""
        sides = self._sides
        owner, _, leaf = name.rpartition("::")
        found = set()
        for parameter in function.params:
            for word in IDENT_RE.findall(parameter.type):
                old_type = resolve_type(word, owner, sides.old)
                target = old_type and sides.type_target(old_type)
                if target:
                    scope = target.rpartition("::")[0]
                    found.add(f"{scope}::{leaf}" if scope else leaf)
        return found

    def _base_member(self, function: Function, name: str) -> str | None:
        """The public base member that lookup of the removed *name* finds."""
        owner, _, leaf = name.rpartition("::")
        new = self._sides.new
        if (
            owner not in self._sides.old.types
            or function.is_virtual
            or leaf[:1] in ("{", "~")
            or leaf == "operator="
            or name in new.functions
        ):
            return None
        found = self._from_bases(owner, leaf, 0)
        if found is None or len(found) != 1:
            return None
        (target,) = found
        matches = [
            candidate
            for candidate in new.functions.get(target, ())
            if self._sides.same_function(
                function, candidate, owner, target.rpartition("::")[0]
            )
        ]
        return target if matches else None

    def _from_bases(self, owner: str, leaf: str, depth: int) -> set[str] | None:
        """Where *leaf* is found through the bases; ``None`` when unknown."""
        new = self._sides.new
        records = new.types.get(owner, [])
        if len(records) != 1 or depth > 32:
            return None
        record = records[0]
        access = base_accesses(record)
        bases = fact_values(record.bases_fact)
        if (
            fact_values(record.virtual_bases_fact) != []
            or bases is None
            or access is None
        ):
            return None
        found: set[str] = set()
        for base in bases:
            name = resolve_type(base, owner, new) if "<" not in base else None
            if name is None or name not in new.types:
                return None
            # CastXML writes a base by its leaf, which several types can share.
            leaf_name = base.rpartition("::")[2]
            if sum(t.rpartition("::")[2] == leaf_name for t in new.types) != 1:
                return None
            member = f"{name}::{leaf}"
            if new.declares(member) or any(
                f.name == leaf for r in new.types[name] for f in r.fields
            ):
                inner: set[str] | None = {member}
            else:
                inner = self._from_bases(name, leaf, depth + 1)
            if inner is None:
                return None
            if inner and access.get(base) != "public":
                return None
            found |= inner
        return found

    def _template_function(self, symbol: str) -> str | None:
        """A template's removal names the pattern; the finding covers every
        overload the new side no longer accepts."""
        sides = self._sides
        name = sides.old.transparent(symbol)
        if name not in sides.old.template_functions:
            return None
        for target in sorted(sides.reached(symbol)):
            before, after = (
                [p for _, params, _ in decode_signatures(row) for p in params]
                for row in (
                    sides.old.template_functions[name],
                    sides.new.template_functions.get(target) or "[]",
                )
            )
            if sides.same_template_function(
                name, target
            ) and sides.keeps_argument_lookup(name, target, before, after):
                return target
        return None

    def _variable(self, change: Change) -> str | None:
        for name, variables in self._sides.old.variables.items():
            for variable in variables:
                if variable.mangled == change.symbol:
                    if not is_export_confirmed_absent(variable):
                        return None
                    return self._same_variable(name, variable)
        return None

    def _same_variable(self, name: str, variable: Variable) -> str | None:
        sides = self._sides
        written = qualified_variable_name(
            variable.entity_id, variable.name, mangled=variable.mangled
        )
        # A name its reader could not tell the scope of is only looked up as is.
        if sides.old.transparent(written) != name:
            written = name
        for target in sorted(sides.reached(written)):
            for candidate in sides.new.variables.get(target, ()):
                if sides.same_variable(name, target, variable, candidate):
                    return target
        return None

    def _constant(self, change: Change) -> str | None:
        sides = self._sides
        name = sides.old.transparent(change.symbol)
        if name not in sides.old.constants:
            return None
        for target in sorted(sides.reached(change.symbol)):
            if sides.same_constant(name, target):
                return target
        return None

    def _typedef(self, change: Change) -> str | None:
        sides = self._sides
        named = change.symbol
        if change.entity_id is not None:
            named = render_display_name_or_leaf(change.entity_id)
        name = sides.old.transparent(named)
        for target in sorted(sides.reached(named)):
            if sides.same_typedef(name, target):
                return target
        return None

    def respelled(self, change: Change) -> bool:
        """Whether a slot's type only moved with its old name kept."""
        sides = self._sides
        if change.kind in _SIGNATURES:
            before = self._old_functions.get(change.symbol)
            after = self._new_functions.get(change.symbol)
            if (
                before is None
                or after is None
                or len(before.params) != len(after.params)
            ):
                return False
            if (
                before.is_compiler_generated
                and after.is_compiler_generated
                and self._other_version(before, change)
            ):
                return True
            scope = sides.old.transparent(function_name(before)).rpartition("::")[0]
            pairs = [
                (before.return_type, after.return_type),
                *((o.type, n.type) for o, n in zip(before.params, after.params)),
            ]
            if any(o != n for o, n in pairs):
                return all(sides.same_spelling(o, n, scope, scope) for o, n in pairs)
            # One spelling names two types: the finding has their full names.
        old_type, new_type = change.old_value, change.new_value
        if not old_type or not new_type or old_type == new_type:
            return False
        named = self._types.get(change.entity_id) if change.entity_id else None
        scope = sides.old.transparent(named or change.qualified_name or change.symbol)
        return sides.same_spelling(old_type, new_type, scope, scope)

    def _other_version(self, before: Function, change: Change) -> bool:
        """Whether an implicit member was paired with another version's.

        CastXML names an implicit member without the inline namespaces, so
        when the class of ``a::v1`` stays beside a new inline ``a::v2``, their
        members meet under one key. The old class is still there, and its own
        definition is compared under its own name."""
        named = {n for n in IDENT_RE.findall(change.old_value or "") if "::" in n}
        records = {record.qualified_name for record in self._new.declarations.types} & {
            record.qualified_name for record in self._old.declarations.types
        }
        return bool(
            synthetic_ctor_owner(before.mangled) is not None
            and named
            and named <= records
        )

    def _never_exported(self, function: Function) -> bool:
        """CastXML gives a constructor or destructor no symbol to look up, so
        the export table is searched for its class."""
        owner, _, leaf = function_name(function).rpartition("::")
        return is_export_confirmed_absent(function) or (
            leaf in ("{ctor}", "{dtor}")
            and not is_mangled_identity(function.mangled)
            and not self._sides.is_exported(owner)
        )

    def batch_verdict(self, change: Change) -> Verdict | None:
        """The grade of a rename batch none of whose members had an export:
        that of the removals it rolls up."""
        if not self._by_name:
            for function in self._old_functions.values():
                for name in batch_member_names(function):
                    self._by_name.setdefault(name, []).append(function)
        members = [
            self._by_name.get(name) for name in (change.old_value or "").split(", ")
        ]
        if not all(members) or not all(
            self._never_exported(f) for m in members for f in m or ()
        ):
            return None
        kept = all(
            self._reached_function(function) is not None
            for member in members
            for function in member or ()
        )
        return Verdict.COMPATIBLE if kept else Verdict.API_BREAK


def _retained(old: AbiSnapshot, new: AbiSnapshot) -> _Retained | None:
    before, after = scope_lookup(old), scope_lookup(new)
    if before is None and after is None:
        before, after = debug_scope_lookups(old, new)
    if before is None or after is None:
        return None
    exports = frozenset(s.name for s in old.elf.symbols) if old.elf else frozenset()
    return _Retained(old, new, NameEquivalence(before, after, exports, (old, new)))


def refine_retained_names(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the removals in *changes* whose name the new headers keep.

    Mutates the matching changes in place and returns the same list.
    """
    kinds = _RESPELLED | _REMOVALS | _PAIRED | {ChangeKind.SYMBOL_RENAMED_BATCH}
    candidates = [
        change
        for change in changes
        if change.kind in kinds and change.effective_verdict is not Verdict.COMPATIBLE
    ]
    if not candidates:
        return changes
    if (
        old.cxx_source_names is None
        or new.cxx_source_names is None
        or "c" in (old.language_profile, new.language_profile)
    ):
        # Debug information does not show all that a caller could name, and a
        # type that stands in no scope kept its name.
        candidates = [
            change
            for change in candidates
            if change.kind in _RESPELLED
            and "::" in f"{change.old_value}{change.new_value}"
        ]
    if not candidates or (retained := _retained(old, new)) is None:
        return changes
    for change in candidates:
        if change.kind is ChangeKind.SYMBOL_RENAMED_BATCH:
            verdict = retained.batch_verdict(change)
            if verdict is not None:
                change.effective_verdict = verdict
                change.modulation_rule = "symbol_renamed_batch.no_export"
                change.modulation_reason = (
                    "none of the renamed declarations had an exported symbol"
                )
        elif change.kind in _RESPELLED:
            if retained.respelled(change):
                change.effective_verdict = Verdict.COMPATIBLE
                change.modulation_rule = "type_respelled.name_kept"
                change.modulation_reason = (
                    "the type moved and its old name still names it"
                )
        elif (target := retained.target(change)) is not None:
            change.effective_verdict = Verdict.COMPATIBLE
            change.modulation_rule = "removed.name_kept"
            change.modulation_reason = (
                f"the name still reaches the equivalent {target} in the new headers"
            )
    return changes
