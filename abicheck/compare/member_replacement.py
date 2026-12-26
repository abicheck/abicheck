# SPDX-License-Identifier: Apache-2.0
"""What a caller finds under a class member's name after a using-declaration.

``class S : private E { public: using E::f; };`` gives ``S`` the name ``f``.
When the declaration goes, the name can still be found: the class declares its
own ``f``, or another base has one. A caller is unaffected only when what the
name finds serves every old use, so the two members are compared here by
access, type, value and signature, not by name. Lookup is the language's: the
class's own declarations hide those of its bases ([class.member.lookup]).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ..diff_cxx_rules import itanium_scope_components_with_template_positions
from ..model import AccessLevel, resolved_fact_value, source_name_table as keys
from ..model.execution_cache import memoized_property
from ..model.name_decoration.itanium_structors import sibling_spellings
from ..model.resolved_constants import resolved_constant_values
from ..model.source_name_table import CONSTRUCTOR, Member, family_rows
from ..model.specialization_spelling import split_top_level
from ..model.unnamed_enums import ENUMERATOR_PREFIX
from ..name_classification import canonicalize_type_name
from .declared_scopes import ScopeLookup, resolve_type, scope_lookup
from .name_equivalence import NameEquivalence
from .template_signature import accepts_every_call
from .template_surface import strip_template_args

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.declarations import Function
    from ..model.entities import RecordType

__all__ = ["MemberReplacement"]

_DEPTH = 32


@dataclass(frozen=True)
class _Entity:
    """One declaration a member name finds."""

    #: ``function``, ``type``, ``value`` or ``field``.
    form: str
    #: The class that declares it, where its type is spelled.
    owner: str
    #: A type's own or aliased spelling; the type of a value or field.
    spelled: str = ""
    #: A constant's value; ``None`` when there is none or it is not known.
    value: str | None = None
    function: Function | None = None
    #: ``None`` for a deleted function that only its parameter list records.
    parameters: str | None = None
    #: Whether code outside the class may use it.
    usable: bool = True


class _Side:
    """Class member lookup over one snapshot."""

    def __init__(self, snapshot: AbiSnapshot, scopes: ScopeLookup) -> None:
        self.scopes = scopes
        self._by_symbol = snapshot.function_map
        self._table = scopes.table
        self._constants = {
            scopes.transparent(name): value
            for name, (_, value) in resolved_constant_values(snapshot).items()
        }
        self._nonpublic = {
            scopes.transparent(name)
            for family in (keys.NONPUBLIC_TYPE, keys.NONPUBLIC_ENUMERATOR)
            for name in family_rows(self._table, family)
        }

    @memoized_property
    def _deleted(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for signature, value in family_rows(self._table, keys.DELETED).items():
            name = value.partition("\n")[0]
            parameters = signature[len(name) :]
            found.setdefault(self.scopes.transparent(name), []).append(parameters)
        return found

    @memoized_property
    def _enumerators(self) -> dict[str, tuple[str, str, bool]]:
        """Unscoped enumerator -> ``(enumeration, value, usable)``."""
        return {
            f"{enum.rpartition('::')[0]}::{member.name}": (
                enum,
                str(member.value),
                enum not in self._nonpublic,
            )
            for enum, records in self.scopes.enums.items()
            for record in records
            if not record.is_scoped
            for member in record.members
        }

    def record(self, name: str) -> RecordType | None:
        records = self.scopes.types.get(name, [])
        return records[0] if len(records) == 1 else None

    def recorded(self, name: str) -> str:
        """*name*, or the one instance recorded for its template: a base can be
        spelled without the arguments that have a default."""
        instances = self._instances.get(strip_template_args(name), ())
        if name in self.scopes.types or "<" not in name or len(instances) != 1:
            return name
        return instances[0]

    def base_classes(self, name: str) -> list[tuple[str, bool]] | None:
        """``(base, publicly inherited)`` of a class; ``None`` when unknown."""
        record = self.record(name)
        if record is None:
            return None
        facts = (record.bases_fact, record.virtual_bases_fact)
        if any(f is None or not f.is_present for f in facts):
            return None
        access = resolved_fact_value(record.base_access_fact, {})
        return [
            (
                self.recorded(resolve_type(label, name, self.scopes) or label),
                access.get(label) == "public",
            )
            for fact in facts
            for label in resolved_fact_value(fact, [])
        ]

    def _functions(self, owner: str, leaf: str) -> list[Function]:
        """The functions *owner* declares as *leaf*.

        A member of a class template's instance can be recorded under the
        encoded arguments (``EIiE::f``). Those are this instance's when the
        headers have no other one of the template."""
        name = f"{owner}::{leaf}"
        named = self.scopes.functions.get(name, [])
        stem = strip_template_args(owner)
        if named or stem == owner or len(self._instances.get(stem, ())) != 1:
            return named
        scope, _, template = stem.rpartition("::")
        spelled = f"{len(template)}{template}I"
        return [
            function
            for scopes, function in self._encoded_members.get(leaf, ())
            if self.scopes.transparent("::".join(scopes)) == scope
            and spelled in function.mangled
        ]

    @memoized_property
    def _encoded_members(self) -> dict[str, list[tuple[list[str], Function]]]:
        """Name -> members of a class template's instance, with its scopes."""
        found: dict[str, list[tuple[list[str], Function]]] = {}
        for function in self._by_symbol.values():
            place = itanium_scope_components_with_template_positions(function.mangled)
            if place is not None and place[1] == {len(place[0]) - 2}:
                found.setdefault(place[0][-1], []).append((place[0][:-2], function))
        return found

    @memoized_property
    def _instances(self) -> dict[str, list[str]]:
        """Class template -> its instances among the recorded classes."""
        found: dict[str, list[str]] = {}
        for name in self.scopes.types:
            if "<" in name:
                found.setdefault(strip_template_args(name), []).append(name)
        return found

    def declared(self, owner: str, leaf: str) -> list[_Entity]:
        """What *owner* itself declares as *leaf*."""
        name = f"{owner}::{leaf}"
        scopes, public = self.scopes, name not in self._nonpublic
        found = [
            _Entity(
                "function",
                owner,
                function=f,
                usable=f.access is AccessLevel.PUBLIC and not f.is_deleted,
            )
            for f in self._functions(owner, leaf)
        ]
        found += [
            _Entity("function", owner, parameters=parameters, usable=False)
            for parameters in self._deleted.get(name, ())
        ]
        if leaf == CONSTRUCTOR:
            return found
        if name in scopes.typedefs:
            found.append(_Entity("type", owner, scopes.typedefs[name], usable=public))
        elif name in scopes.types or name in scopes.enums:
            found.append(_Entity("type", owner, name, usable=public))
        for variable in scopes.variables.get(name, ()):
            usable = variable.access is AccessLevel.PUBLIC
            value = self._constants.get(name)
            found.append(_Entity("value", owner, variable.type, value, usable=usable))
        if name in self._enumerators:
            enum, value, usable = self._enumerators[name]
            usable = usable and public
            found.append(_Entity("value", owner, enum, value, usable=usable))
        for field in r.fields if (r := self.record(owner)) is not None else ():
            if field.name == leaf:
                usable = field.access is AccessLevel.PUBLIC
                found.append(_Entity("field", owner, field.type, usable=usable))
        return found

    def introduced(self, owner: str, leaf: str) -> list[_Entity]:
        """What the using-declarations of *owner* name as *leaf*."""
        targets = keys.decode_members(self._table.get(f"{keys.USING}{owner}::{leaf}"))
        found = [self.target(owner, member) for member in targets]
        return [entity for entity in found if entity is not None]

    def target(self, derived: str, member: Member) -> _Entity | None:
        """The declaration a using-declaration of *derived* names."""
        _, owner, leaf, parameters, symbol, _ = member
        owner = self._instance(derived, owner)
        declared = self.declared(owner, leaf)
        if member[0] == "function":
            symbols = {symbol, *sibling_spellings(symbol)}
            if symbol in self._by_symbol:
                found = self._by_symbol[symbol]
                declared = [_Entity("function", owner, function=found)]
            exact = [
                e for e in declared if e.function and e.function.mangled in symbols
            ]
            declared = exact or [
                entity
                for entity in declared
                if entity.function is not None
                and _parameters(entity.function) == _written(parameters)
            ]
        if len(declared) != 1:
            return None
        # The using-declaration's own access is the one that counts.
        return replace(declared[0], usable=declared[0].parameters is None)

    def _instance(self, derived: str, owner: str) -> str:
        """The base of *derived* a using-declaration's class is. The rows name
        a class template's instance without its arguments."""
        named = self.record(owner)
        if named is not None and not named.is_template_pattern:
            return owner
        pending = [derived]
        seen: set[str] = set()
        while pending and len(seen) < _DEPTH:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if strip_template_args(name) == owner:
                return self.recorded(name)
            pending += [base for base, _ in self.base_classes(name) or ()]
        return owner

    def lookup(self, owner: str, leaf: str, depth: int = 0) -> list[_Entity] | None:
        """What code outside *owner* finds for ``owner::leaf``; ``None`` when a
        class on the way is not recorded."""
        if found := [*self.declared(owner, leaf), *self.introduced(owner, leaf)]:
            return found
        bases = self.base_classes(owner)
        if bases is None or depth > _DEPTH:
            return None
        pattern = f"{keys.TEMPLATE_FUNCTION}{strip_template_args(owner)}::{leaf}"
        if pattern in self._table:
            return None  # Declared, but not recorded for this instance.
        if leaf == CONSTRUCTOR:
            return []
        inherited = []
        for base, public in bases:
            entities = self.lookup(base, leaf, depth + 1)
            if entities is None:
                return None
            if entities:
                inherited.append(
                    [replace(e, usable=e.usable and public) for e in entities]
                )
        if len(inherited) > 1:  # ambiguous
            return [replace(e, usable=False) for group in inherited for e in group]
        return inherited[0] if inherited else []


class MemberReplacement:
    """Whether a name that lost its using-declaration still serves its users."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._snapshots = old, new

    @memoized_property
    def _sides(self) -> tuple[_Side, _Side, NameEquivalence] | None:
        old, new = self._snapshots
        before, after = scope_lookup(old), scope_lookup(new)
        if before is None or after is None:
            return None
        exports = frozenset(s.name for s in old.elf.symbols) if old.elf else frozenset()
        types = NameEquivalence(before, after, exports, self._snapshots)
        return _Side(old, before), _Side(new, after), types

    def serves(self, name: str, member: Member) -> bool | None:
        """Whether every use of *name* that found *member* finds an equal one;
        ``None`` when the headers do not record enough to tell."""
        if self._sides is None:
            return None
        old, new, types = self._sides
        owner, _, leaf = old.scopes.transparent(name).rpartition("::")
        wanted = old.target(owner, member)
        found = new.lookup(owner, leaf)
        if found is None:
            return None
        if not any(entity.usable for entity in found):
            return False
        if wanted is None:
            return None
        if wanted.function is not None:
            return _serves_calls(wanted, found, types)
        return len(found) == 1 and _same_entity(wanted, found[0], types)


def _same_entity(old: _Entity, new: _Entity, types: NameEquivalence) -> bool:
    if old.form != new.form:
        return False
    if old.form == "value":
        if old.value != new.value:
            return False
        # Nobody can write the type of an unnamed enumeration's constant: the
        # value is all that a caller has.
        if old.value is not None and any(
            ENUMERATOR_PREFIX in spelled for spelled in (old.spelled, new.spelled)
        ):
            return True
    if types.same_spelling(old.spelled, new.spelled, old.owner, new.owner):
        return True
    # A type that moved into the class keeps its uses; a second one is another.
    return (
        old.form in ("type", "value")
        and old.spelled not in types.old.typedefs
        and types.old.names_type(old.spelled)
        and not types.new.names_type(old.spelled)
        and types.new.names_type(new.spelled)
        and types.same_type(old.spelled, new.spelled)
    )


def _serves_calls(
    old: _Entity, found: Iterable[_Entity], types: NameEquivalence
) -> bool:
    before = old.function
    assert before is not None
    accepted = False
    for new in found:
        after = new.function

        def same(o: str, n: str, scope: str = new.owner) -> bool:
            return types.same_spelling(o, n, old.owner, scope)

        if after is None:
            if new.parameters is not None and _parameters(before) == _written(
                new.parameters
            ):
                return False  # overload resolution picks the deleted one
        elif not new.usable:
            if _parameters(before) == _parameters(after):
                return False
        elif _accepts(before, after, same):
            accepted = True
    return accepted


def _accepts(
    old: Function, new: Function, same_type: Callable[[str, str], bool]
) -> bool:
    """Whether every use of *old* compiles to the same use of *new*."""
    evaluated, now = (
        fact.value if (fact := f.constexpr_function_fact) is not None else None
        for f in (old, new)
    )
    return (
        accepts_every_call(_signature(old), _signature(new), same_type)
        and (new.ref_qualifier != "&&" or old.ref_qualifier == "&&")
        and (new.is_static or not old.is_static)
        and bool(new.is_variadic) == bool(old.is_variadic)
        and (not new.is_explicit or bool(old.is_explicit))
        and not (evaluated and now is False)
    )


def _signature(function: Function) -> tuple[str, tuple[str, ...], str]:
    return (
        function.return_type,
        tuple(p.type + ("=" if p.default is not None else "") for p in function.params),
        _qualifiers(function),
    )


def _qualifiers(function: Function) -> str:
    words = [
        "const" if function.is_const else "",
        "volatile" if function.is_volatile else "",
        function.ref_qualifier,
    ]
    return " ".join(w for w in words if w)


def _parameters(function: Function) -> tuple[tuple[str, ...], str]:
    types = tuple(canonicalize_type_name(p.type) for p in function.params)
    return types, _qualifiers(function)


def _written(parameters: str) -> tuple[tuple[str, ...], str]:
    """The parameter list of a source-name row, as :func:`_parameters` reads."""
    inside, _, qualifiers = parameters.rpartition(")")
    listed = inside.partition("(")[2]
    return (
        tuple(
            canonicalize_type_name(p.strip())
            for p in split_top_level(listed, ",")
            if p.strip()
        ),
        " ".join(w for w in qualifiers.split() if w.partition("(")[0] != "noexcept"),
    )
