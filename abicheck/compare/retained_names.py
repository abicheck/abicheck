# SPDX-License-Identifier: Apache-2.0
"""Grade a header-only removal whose old name still names the same entity.

``namespace a { struct S; }`` moved to ``b`` with ``namespace a { using b::S; }``
left behind, or an inline method moved to a public base, removes a declaration
and no name: every caller of ``a::S`` or ``&B::f`` still compiles to the same
thing. The removal stays on record and is graded compatible, with the entity
the name now reaches as its reason.

Only a declaration without an export qualifies, since a moved export has a new
symbol. The entity reached must be equivalent (:class:`_Equivalence`): a move
that also changes a layout, a value or a signature keeps its finding, and so
does a name that reaches nothing or more than one candidate. A function an
unqualified call found through its arguments must still be found that way.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.resolved_type import is_tag_text
from ..model.semantic_ir_legacy_adapter import render_display_name_or_leaf
from ..model.surface_facts import is_binary_exported, is_export_confirmed_absent
from ..model.synthetic_key import synthetic_ctor_owner
from ..model.type_identifiers import IDENT_RE
from .scope_lookup import ScopeLookup, function_name, members_of, scope_lookup
from .template_signature import accepts_every_call, decode_signatures

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.declarations import Function, Variable
    from ..model.entities import EnumType, RecordType
    from ..model.fact import Fact
    from ..model.identity import EntityId

__all__ = ["refine_retained_names"]

_REMOVALS = frozenset(
    {
        ChangeKind.TYPE_REMOVED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.VAR_REMOVED,
        ChangeKind.CONSTANT_REMOVED,
        ChangeKind.TYPEDEF_REMOVED,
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
_SIGNATURES = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
    }
)


def _prefixes(scope: str) -> list[str]:
    """*scope* and each scope around it, innermost first, then the global one."""
    parts = scope.split("::") if scope else []
    return ["::".join(parts[:end]) for end in range(len(parts), -1, -1)]


class _Equivalence:
    """Whether an old declaration and the new one its name reaches agree."""

    def __init__(self, old: ScopeLookup, new: ScopeLookup, exports: frozenset[str]):
        self.old = old
        self.new = new
        self._exports = exports
        #: ``(old name, new name)`` -> whether the types agree; an entry in
        #: progress counts as equal, so a self-referential type can agree.
        self._types: dict[tuple[str, str], bool] = {}

    def type_target(self, name: str) -> str | None:
        """The one new type the old type *name* still reaches unchanged."""
        reached = [
            target
            for target in self.new.reached(name)
            if target in self.new.types
            or target in self.new.enums
            or target in self.new.template_classes
        ]
        if len(reached) != 1 or not self.same_type(name, reached[0]):
            return None
        return reached[0]

    def same_type(self, name: str, target: str) -> bool:
        pair = (name, target)
        if pair not in self._types:
            self._types[pair] = True
            self._types[pair] = self._same_type(name, target)
        return self._types[pair]

    def _same_type(self, name: str, target: str) -> bool:
        old_enums, new_enums = (
            self.old.enums.get(name, []),
            self.new.enums.get(target, []),
        )
        if len(old_enums) == 1 and len(new_enums) == 1:
            return self._same_enum(name, old_enums[0], new_enums[0])
        if self._is_exported(name):
            return False
        if name in self.old.template_classes:
            return self._same_template(name, target)
        old_types, new_types = (
            self.old.types.get(name, []),
            self.new.types.get(target, []),
        )
        return (
            len(old_types) == 1
            and len(new_types) == 1
            and self._same_record(name, target, old_types[0], new_types[0])
        )

    def _is_exported(self, name: str) -> bool:
        """Whether an old export (a member, a typeinfo) embeds the type's name."""
        parts = name.split("::")
        encoded = "".join(f"{len(part)}{part}" for part in parts)
        return any(encoded in symbol for symbol in self._exports)

    def _same_enum(self, name: str, before: EnumType, after: EnumType) -> bool:
        if (
            before.is_scoped != after.is_scoped
            or before.underlying_type != after.underlying_type
            or [(m.name, m.value) for m in before.members]
            != [(m.name, m.value) for m in after.members]
        ):
            return False
        if before.is_scoped:
            return True
        # An unscoped enumeration's members are names of its own scope too.
        scope = name.rpartition("::")[0]
        owner = self.new.transparent(after.qualified_name or after.name)
        inner = owner.rpartition("::")[0]
        return scope == inner or all(
            self._offers_enumerator(scope, inner, member.name)
            for member in before.members
        )

    def _offers_enumerator(self, scope: str, inner: str, leaf: str) -> bool:
        written = f"{scope}::{leaf}" if scope else leaf
        declared = f"{inner}::{leaf}" if inner else leaf
        return declared in self.new.reached(written)

    def _same_record(
        self, name: str, target: str, before: RecordType, after: RecordType
    ) -> bool:
        if (
            (before.kind == "union") != (after.kind == "union")
            or before.size_bits != after.size_bits
            or before.alignment_bits != after.alignment_bits
            or before.is_opaque != after.is_opaque
            or before.is_template_pattern != after.is_template_pattern
            or len(before.fields) != len(after.fields)
            or _length(before.vtable_fact) != _length(after.vtable_fact)
            or _access_list(before) != _access_list(after)
        ):
            return False
        for old_fact, new_fact in (
            (before.bases_fact, after.bases_fact),
            (before.virtual_bases_fact, after.virtual_bases_fact),
        ):
            old_bases, new_bases = _values(old_fact), _values(new_fact)
            if old_bases is None or new_bases is None:
                return False
            if len(old_bases) != len(new_bases) or not all(
                self.same_spelling(o, n, name, target)
                for o, n in zip(old_bases, new_bases)
            ):
                return False
        return all(
            o.name == n.name
            and o.offset_bits == n.offset_bits
            and o.bitfield_bits == n.bitfield_bits
            and o.access == n.access
            and o.is_const == n.is_const
            and o.is_volatile == n.is_volatile
            and o.is_mutable == n.is_mutable
            and self.same_spelling(o.type, n.type, name, target)
            for o, n in zip(before.fields, after.fields)
        )

    def _same_template(self, name: str, target: str) -> bool:
        after = self.new.template_classes.get(target)
        if after is None:
            return False
        old_bases, old_fields = json.loads(self.old.template_classes[name])
        new_bases, new_fields = json.loads(after)
        if (
            len(old_bases) != len(new_bases)
            or [f for f, _ in old_fields] != [f for f, _ in new_fields]
            or not all(
                self.same_spelling(o, n, name, target)
                for o, n in zip(
                    [*old_bases, *(t for _, t in old_fields)],
                    [*new_bases, *(t for _, t in new_fields)],
                )
            )
        ):
            return False
        return all(
            self.same_template_function(f"{name}::{leaf}", f"{target}::{leaf}")
            for leaf in members_of(name, self.old.template_functions)
        ) and all(
            self.same_spelling(
                self.old.template_aliases[f"{name}::{leaf}"],
                self.new.template_aliases.get(f"{target}::{leaf}", ""),
                name,
                target,
            )
            for leaf in members_of(name, self.old.template_aliases)
        )

    def same_template_function(self, name: str, target: str) -> bool:
        """Whether every old overload is still callable the same way."""
        after = decode_signatures(self.new.template_functions.get(target) or "[]")
        scopes = (name.rpartition("::")[0], target.rpartition("::")[0])
        return all(
            any(
                accepts_every_call(
                    old, new, lambda o, n: self.same_spelling(o, n, *scopes)
                )
                for new in after
            )
            for old in decode_signatures(self.old.template_functions[name])
        )

    def same_spelling(self, before: str, after: str, old_in: str, new_in: str) -> bool:
        """Whether two type spellings, each read in its own scope, agree.

        Every name in them must be the same word, or the old one must still
        reach the new one with an equal definition.
        """
        old_names, new_names = IDENT_RE.findall(before), IDENT_RE.findall(after)
        old_shape, new_shape = (
            "".join(IDENT_RE.sub("@", text).split()) for text in (before, after)
        )
        if old_shape != new_shape:
            return False
        return all(
            self._same_name(o, n, old_in, new_in) for o, n in zip(old_names, new_names)
        )

    def _same_name(self, before: str, after: str, old_in: str, new_in: str) -> bool:
        old_name = _resolve(before, old_in, self.old)
        new_name = _resolve(after, new_in, self.new)
        if old_name is None and new_name is None:
            return before == after
        if old_name is None or new_name is None:
            return False
        if new_name not in self.new.reached(old_name) and (
            # ``a::S`` of an inline ``a::v1`` is ``a::v1::S`` once another
            # version is the inline one: its own name, not what the old finds.
            self.old.transparent(new_name) != old_name
        ):
            return False
        if old_name == new_name:
            return True
        if old_name in self.old.typedefs and new_name in self.new.typedefs:
            return self.same_spelling(
                self.old.typedefs[old_name],
                self.new.typedefs[new_name],
                old_name.rpartition("::")[0],
                new_name.rpartition("::")[0],
            )
        return self.same_type(old_name, new_name)

    def _associated(self, side: ScopeLookup, spelled: str, scope: str) -> set[str]:
        """The namespaces an argument of type *spelled* brings into a call."""
        found: set[str] = set()
        pending = [_resolve(name, scope, side) for name in IDENT_RE.findall(spelled)]
        seen: set[str] = set()
        while pending:
            name = pending.pop()
            if name is None or name in seen:
                continue
            seen.add(name)
            namespace = name.rpartition("::")[0]
            if name in side.typedefs:
                pending += [
                    _resolve(target, namespace, side)
                    for target in IDENT_RE.findall(side.typedefs[name])
                ]
                continue
            for record in side.types.get(name, ()):
                bases = [
                    *(_values(record.bases_fact) or ()),
                    *(_values(record.virtual_bases_fact) or ()),
                ]
                pending += [_resolve(base, name, side) for base in bases]
            while namespace in side.types or namespace in side.template_classes:
                namespace = namespace.rpartition("::")[0]
            found.add(namespace)
        return found

    def keeps_argument_lookup(
        self, name: str, target: str, before: list[str], after: list[str]
    ) -> bool:
        """Whether an unqualified call that found *name* through an argument's
        type finds *target* that way in the new headers."""
        leaf = name.rpartition("::")[2]

        def finds(side: ScopeLookup, declared: str, types: list[str]) -> bool:
            scope = declared.rpartition("::")[0]
            return any(
                declared in side.argument_lookup(namespace, leaf)
                for spelled in types
                for namespace in self._associated(side, spelled, scope)
            )

        return not finds(self.old, name, before) or finds(self.new, target, after)

    def same_function(
        self, before: Function, after: Function, old_in: str, new_in: str
    ) -> bool:
        """Whether every use of *before* is still the same use of *after*."""
        constexpr = before.constexpr_function_fact
        return (
            not after.is_deleted
            and after.access == before.access
            and before.is_virtual == after.is_virtual
            and before.is_static == after.is_static
            and before.is_const == after.is_const
            and before.is_volatile == after.is_volatile
            and before.ref_qualifier == after.ref_qualifier
            and before.is_variadic == after.is_variadic
            and before.is_explicit == after.is_explicit
            and (after.is_noexcept or not before.is_noexcept)
            and (constexpr is None or constexpr == after.constexpr_function_fact)
            and len(before.params) == len(after.params)
            and self.same_spelling(
                before.return_type, after.return_type, old_in, new_in
            )
            and all(
                self.same_spelling(o.type, n.type, old_in, new_in)
                and (o.default is None or o.default == n.default)
                for o, n in zip(before.params, after.params)
            )
        )


def _base_accesses(record: RecordType) -> dict[str, str] | None:
    """Each direct base's access, by its spelling; ``None`` when unknown."""
    fact = record.base_access_fact
    return fact.value if fact.is_present else None


def _values(fact: Fact[list[str]] | None) -> list[str] | None:
    return fact.value if fact is not None and fact.is_present else None


def _length(fact: Fact[list[str]] | None) -> int | None:
    values = _values(fact)
    return None if values is None else len(values)


def _access_list(record: RecordType) -> list[str] | None:
    """The access of each base in order, since a moved base has a new name."""
    accesses = _base_accesses(record)
    if accesses is None:
        return None
    bases = _values(record.bases_fact), _values(record.virtual_bases_fact)
    return [accesses.get(base, "") for names in bases for base in names or ()]


def _resolve(name: str, scope: str, side: ScopeLookup) -> str | None:
    """The type *name* means inside *scope*, by unqualified lookup."""
    for prefix in _prefixes(scope):
        written = side.transparent(f"{prefix}::{name}" if prefix else name)
        reached = side.reached(written)
        # An alias left behind reaches itself and the type it names.
        for declared in (
            side.types,
            side.enums,
            side.template_classes,
            side.typedefs,
            side.template_aliases,
        ):
            if targets := [target for target in reached if target in declared]:
                return min(targets)
    return None


class _Retained:
    def __init__(self, old: AbiSnapshot, new: AbiSnapshot, sides: _Equivalence):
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
            ChangeKind.INLINE_FUNCTION_REMOVED: self._function,
            ChangeKind.VAR_REMOVED: self._variable,
            ChangeKind.CONSTANT_REMOVED: self._constant,
            ChangeKind.TYPEDEF_REMOVED: self._typedef,
        }
        return by_kind[change.kind](change)

    def _type(self, change: Change) -> str | None:
        if is_tag_text(change.old_value):
            return None  # ``enum T``: the alias left behind takes no ``enum``.
        named = self._types.get(change.entity_id) if change.entity_id else None
        name = self._sides.old.transparent(
            named or change.qualified_name or change.symbol
        )
        return self._sides.type_target(name)

    def _function(self, change: Change) -> str | None:
        function = self._old_functions.get(change.symbol)
        if function is None:
            return self._template_function(change.symbol)
        return self._reached_function(function)

    def _reached_function(self, function: Function) -> str | None:
        if is_binary_exported(function) or function.is_hidden_friend:
            return None
        name = self._sides.old.transparent(function_name(function))
        owner = name.rpartition("::")[0]
        for target in sorted(self._sides.new.reached(name)):
            scope = target.rpartition("::")[0]
            for candidate in self._sides.new.functions.get(target, ()):
                if (
                    candidate.mangled != function.mangled
                    and self._sides.same_function(function, candidate, owner, scope)
                    and self._sides.keeps_argument_lookup(
                        name,
                        target,
                        [p.type for p in function.params],
                        [p.type for p in candidate.params],
                    )
                ):
                    return target
        return self._base_member(function, name)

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
        access = _base_accesses(record)
        bases = _values(record.bases_fact)
        if _values(record.virtual_bases_fact) != [] or bases is None or access is None:
            return None
        found: set[str] = set()
        for base in bases:
            name = _resolve(base, owner, new) if "<" not in base else None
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
        for target in sorted(sides.new.reached(name)):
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
        for target in sorted(sides.new.reached(name)):
            for candidate in sides.new.variables.get(target, ()):
                if (
                    candidate.is_const == variable.is_const
                    and candidate.value == variable.value
                    and candidate.access == variable.access
                    and sides.same_spelling(
                        variable.type,
                        candidate.type,
                        name.rpartition("::")[0],
                        target.rpartition("::")[0],
                    )
                ):
                    return target
        return None

    def _constant(self, change: Change) -> str | None:
        sides = self._sides
        name = sides.old.transparent(change.symbol)
        value = sides.old.constants.get(name)
        if value is None:
            return None
        for target in sorted(sides.new.reached(name)):
            if sides.new.constants.get(target) == value:
                return target
        return None

    def _typedef(self, change: Change) -> str | None:
        sides = self._sides
        named = change.symbol
        if change.entity_id is not None:
            named = render_display_name_or_leaf(change.entity_id)
        name = sides.old.transparent(named)
        aliased = sides.old.typedefs.get(name) or sides.old.template_aliases.get(name)
        if aliased is None:
            return None
        for target in sorted(sides.new.reached(name)):
            now = sides.new.typedefs.get(target) or sides.new.template_aliases.get(
                target
            )
            if now is not None and sides.same_spelling(
                aliased,
                now,
                name.rpartition("::")[0],
                target.rpartition("::")[0],
            ):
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
            return any(o != n for o, n in pairs) and all(
                sides.same_spelling(o, n, scope, scope) for o, n in pairs
            )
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

    def batch_verdict(self, change: Change) -> Verdict | None:
        """The grade of a rename batch none of whose members had an export:
        that of the removals it rolls up."""
        if not self._by_name:
            for function in self._old_functions.values():
                for name in (function.name, function_name(function)):
                    self._by_name.setdefault(name, []).append(function)
        members = [
            self._by_name.get(name) for name in (change.old_value or "").split(", ")
        ]
        if not all(members) or any(
            not is_export_confirmed_absent(f) for m in members for f in m or ()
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
    if before is None or after is None:
        return None
    exports = frozenset(s.name for s in old.elf.symbols) if old.elf else frozenset()
    return _Retained(old, new, _Equivalence(before, after, exports))


def refine_retained_names(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the removals in *changes* whose name the new headers keep.

    Mutates the matching changes in place and returns the same list.
    """
    candidates = [
        change
        for change in changes
        if change.kind in _REMOVALS | _RESPELLED | {ChangeKind.SYMBOL_RENAMED_BATCH}
        and change.effective_verdict is not Verdict.COMPATIBLE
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
