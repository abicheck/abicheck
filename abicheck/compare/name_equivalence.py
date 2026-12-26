# SPDX-License-Identifier: Apache-2.0
"""Whether an old name and a new one stand for the same declaration.

``compare/retained_names`` asks it for a declaration that moved and left its
name behind, ``compare/version_namespaces`` for a name that another version of
the library now answers to.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.surface_facts import is_export_confirmed_absent
from ..model.type_identifiers import IDENT_RE
from ..model.unnamed_enums import ENUMERATOR_PREFIX
from .declared_scopes import ScopeLookup, members_of, resolve_type, template_arguments
from .retained_contract import RetainedContract, fact_values
from .template_signature import accepts_every_call, decode_signatures
from .type_map_pair import Side, TypeMap, TypeMapPair

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.declarations import Function, Variable
    from ..model.entities import EnumType

__all__ = ["NameEquivalence"]


class NameEquivalence:
    """Whether an old declaration and the new one its name reaches agree."""

    def __init__(
        self,
        old: ScopeLookup,
        new: ScopeLookup,
        exports: frozenset[str],
        snapshots: tuple[AbiSnapshot, AbiSnapshot],
        *,
        layout: bool = True,
        by_name: bool = False,
    ):
        """*by_name* compares what a client's source finds, so ``a::v2::S`` can
        stand for ``a::v1::S``; built code needs the type itself. *layout* asks
        for the same objects as well."""
        self.old = old
        self.new = new
        self._exports = exports
        self._layout = layout
        self.by_name = by_name
        old_side, new_side = (side.declarations for side in snapshots)
        self._records = TypeMapPair(TypeMap(old_side.types), TypeMap(new_side.types))
        self._enums = TypeMapPair(TypeMap(old_side.enums), TypeMap(new_side.enums))
        self._contract = RetainedContract(self, *snapshots, layout=layout)
        #: ``(old name, new name)`` -> whether the types agree; an entry in
        #: progress counts as equal, so a self-referential type can agree.
        self._types: dict[tuple[str, str], bool] = {}

    def reached(self, written: str) -> frozenset[str]:
        """What the old name *written* reaches in the new headers.

        A name inside an inline namespace is two names, ``a::S`` and
        ``a::v1::S``, and both have to reach it."""
        stem, instance, arguments = written.partition("<")
        if instance:
            # An instance goes where its template went, with equal arguments.
            return frozenset(
                name
                for template in self.reached(stem)
                for name in self.new.types
                if name.startswith(f"{template}<")
                and self.same_spelling(
                    instance + arguments, name.removeprefix(template), "", ""
                )
            )
        reached = self.new.reached(self.old.transparent(written))
        return reached & self.new.reached(self.new.transparent(written))

    def type_target(self, written: str) -> str | None:
        """The one new type the old type *written* still reaches unchanged."""
        name = self.old.transparent(written)
        if ENUMERATOR_PREFIX in name:
            return self._enumerator_target(name)
        reached = [
            target
            for target in self.reached(written)
            if target in self.new.types
            or target in self.new.enums
            or target in self.new.template_classes
        ]
        if len(reached) != 1 or not self.same_type(name, reached[0]):
            return None
        return reached[0]

    def table_target(self, written: str) -> str | None:
        """The class the old class *written* moved to with its vtable: the
        slots are the same, whatever else is not."""
        name = self.old.transparent(written)
        before = self.old.types.get(name, [])
        reached = [t for t in self.reached(written) if t != name]
        after = self.new.types.get(reached[0], []) if len(reached) == 1 else []
        if len(before) != 1 or len(after) != 1 or self.is_exported(name):
            return None
        return reached[0] if self._contract.same_table(before[0], after[0]) else None

    def concept_target(self, written: str) -> str | None:
        """The concept a removed name still reaches, with one definition."""
        name = self.old.transparent(written)
        for target in sorted(self.reached(written)):
            if target in self.new.concepts and self._contract.same_concept(
                name, target
            ):
                return target
        return None

    def _enumerator_target(self, name: str) -> str | None:
        """The enumerator that *name*, the record of one constant of an unnamed
        enumeration, still leads to with the same value and size."""
        scope, _, record = name.rpartition("::")
        leaf = record.removeprefix(ENUMERATOR_PREFIX).removesuffix("]")
        # ``sizeof(X)`` and the overload ``X`` picks follow the underlying type.
        constants = {
            (m.value, enum.underlying_type)
            for enum in self.old.enums[name]
            for m in enum.members
        }
        reached = self.reached(f"{scope}::{leaf}" if scope else leaf)
        for target in reached if len(reached) == 1 else ():
            declared = {
                (member.value, enumeration.underlying_type)
                for enum, records in self.new.enums.items()
                if enum.rpartition("::")[0] == target.rpartition("::")[0]
                for enumeration in records
                if not enumeration.is_scoped
                for member in enumeration.members
                if member.name == target.rpartition("::")[2]
            }
            if declared == constants:
                return target
        return None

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
        if self.is_exported(name):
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
            and self._contract.same_record(name, target, old_types[0], new_types[0])
        )

    def is_exported(self, name: str) -> bool:
        """Whether an old export (a member, a typeinfo) embeds the type's name."""
        parts = name.partition("<")[0].split("::")
        encoded = "".join(f"{len(part)}{part}" for part in parts)
        return any(encoded in symbol for symbol in self._exports)

    def _same_enum(self, name: str, before: EnumType, after: EnumType) -> bool:
        if (
            before.is_scoped != after.is_scoped
            or before.underlying_type != after.underlying_type
            or not self._same_enumerators(before, after)
        ):
            return False
        if before.is_scoped:
            return True
        # An unscoped enumeration's members are names of its own scope too.
        scope = name.rpartition("::")[0]
        owner = self.new.transparent(after.qualified_name or after.name)
        inner = owner.rpartition("::")[0]
        return scope in (inner, self.old.transparent(inner)) or all(
            self._offers_enumerator(scope, inner, member.name)
            for member in before.members
        )

    def _same_enumerators(self, before: EnumType, after: EnumType) -> bool:
        was = [(m.name, m.value) for m in before.members]
        now = [(m.name, m.value) for m in after.members]
        return was == now or (not self._layout and set(was) <= set(now))

    def _offers_enumerator(self, scope: str, inner: str, leaf: str) -> bool:
        written = f"{scope}::{leaf}" if scope else leaf
        declared = f"{inner}::{leaf}" if inner else leaf
        return declared in self.new.reached(written)

    def _same_template(self, name: str, target: str) -> bool:
        return (
            target in self.new.template_classes
            and self._contract.same_template(name, target)
            and all(
                self.same_template_function(f"{name}::{leaf}", f"{target}::{leaf}")
                for leaf in members_of(name, self.old.template_functions)
            )
            and all(
                self.same_template_alias(f"{name}::{leaf}", f"{target}::{leaf}")
                for leaf in members_of(name, self.old.template_aliases)
            )
        )

    def same_template_alias(self, name: str, target: str) -> bool:
        now = self.new.template_aliases.get(target)
        return (
            now is not None
            and self.same_spelling(
                self.old.template_aliases[name],
                now,
                name.rpartition("::")[0],
                target.rpartition("::")[0],
            )
            and self._contract.same_alias_template(name, target)
        )

    def same_template_function(self, name: str, target: str) -> bool:
        """Whether every old overload is still callable the same way."""
        after = decode_signatures(self.new.template_functions.get(target) or "[]")
        scopes = (name.rpartition("::")[0], target.rpartition("::")[0])
        return self._contract.same_function_template(name, target) and all(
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
        old_name = resolve_type(before, old_in, self.old)
        new_name = resolve_type(after, new_in, self.new)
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
        if old_name in self.old.typedefs and not self.old.defines_type(old_name):
            return self._same_alias(old_name, new_name)
        if old_name == new_name and not self.by_name:
            return self._same_version(old_name) and (
                self._is_compared(old_name) or self.same_type(old_name, new_name)
            )
        return self.same_type(old_name, new_name)

    def _same_alias(self, name: str, target: str) -> bool:
        """Whether an alias of another type still names an equal one."""
        if target not in self.new.typedefs or self.new.defines_type(target):
            return False
        pair = (name, target)
        if pair not in self._types:
            # An alias that only leads back to itself proves nothing.
            self._types[pair] = False
            self._types[pair] = self.same_spelling(
                self.old.typedefs[name],
                self.new.typedefs[target],
                name.rpartition("::")[0],
                target.rpartition("::")[0],
            )
        return self._types[pair]

    def _is_compared(self, name: str) -> bool:
        """Whether the type comparison pairs the old type *name* with a new
        one, so that a change of its definition is a finding of its own."""
        return all(
            self._records.counterpart(Side.OLD, record) is not None
            for record in self.old.types.get(name, ())
        ) and all(
            self._enums.counterpart(Side.OLD, enum) is not None
            for enum in self.old.enums.get(name, ())
        )

    def _same_version(self, name: str) -> bool:
        """Whether the old type *name* was not in an inline namespace that no
        longer leads to the new one."""
        full = {
            declared.qualified_name
            for declared in (
                *self.old.types.get(name, ()),
                *self.old.enums.get(name, ()),
            )
            if declared.qualified_name
        } | self.old.versioned.get(name, set())
        return all(name in self.new.reached(self.new.transparent(f)) for f in full)

    def _associated(self, side: ScopeLookup, spelled: str, scope: str) -> set[str]:
        """The namespaces an argument of type *spelled* brings into a call."""
        found: set[str] = set()
        pending = [
            resolve_type(name, scope, side) for name in IDENT_RE.findall(spelled)
        ]
        seen: set[str] = set()
        while pending:
            name = pending.pop()
            if name is None or name in seen:
                continue
            seen.add(name)
            namespace = name.rpartition("::")[0]
            if name in side.typedefs:
                pending += [
                    resolve_type(target, namespace, side)
                    for target in IDENT_RE.findall(side.typedefs[name])
                ]
                continue
            for record in side.types.get(name, ()):
                bases = [
                    *(fact_values(record.bases_fact) or ()),
                    *(fact_values(record.virtual_bases_fact) or ()),
                ]
                pending += [resolve_type(base, name, side) for base in bases]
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
            before.is_deleted == after.is_deleted
            # A caller that compiled the body itself has nothing to link with.
            and not (
                before.is_inline
                and not after.is_inline
                and is_export_confirmed_absent(after)
            )
            and after.access == before.access
            and before.is_virtual == after.is_virtual
            and (before.is_pure_virtual or not after.is_pure_virtual)
            and (
                not after.is_final
                or before.is_final is True
                or any(record.is_final for record in self.old.types.get(old_in, ()))
            )
            and template_arguments(before) == template_arguments(after)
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

    def gains_deleted_overload(self, name: str, target: str) -> bool:
        return self._contract.offers.gained_deleted(name, target)

    def same_variable(
        self, name: str, target: str, before: Variable, after: Variable
    ) -> bool:
        return (
            after.is_const == before.is_const
            and after.value == before.value
            and after.access == before.access
            and self.same_spelling(
                before.type,
                after.type,
                name.rpartition("::")[0],
                target.rpartition("::")[0],
            )
            and self._contract.same_evaluation(name, target)
        )

    def same_constant(self, name: str, target: str) -> bool:
        return self.new.constants.get(target) == self.old.constants[
            name
        ] and self._contract.same_evaluation(name, target)

    def same_typedef(self, name: str, target: str) -> bool:
        """Whether an alias or alias template still names the same type."""
        if name in self.old.template_aliases:
            return self.same_template_alias(name, target)
        aliased, now = self.old.typedefs.get(name), self.new.typedefs.get(target)
        return (
            aliased is not None
            and now is not None
            and self.same_spelling(
                aliased,
                now,
                name.rpartition("::")[0],
                target.rpartition("::")[0],
            )
        )
