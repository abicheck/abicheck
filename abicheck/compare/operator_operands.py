# SPDX-License-Identifier: Apache-2.0
"""Whether an operator added beside another can be meant by an old expression.

Every ``operator==`` of a namespace shares one name, whatever class it
compares. An expression names no function, it offers operands ([over.match.oper]),
so an operator over other classes changes no old use, unless some operand
converts to the parameters of both. The old use may have been the old operator
or, where every operand is or becomes a number, the built-in one.

``&&``, ``||`` and ``!`` also take a class whose conversion to ``bool`` is
explicit, and every object has a built-in ``&`` and ``,``.

The proof reads the bases, constructors, conversion functions and member
templates the headers declare. Whatever it cannot read is taken to convert,
and an operator template is taken to accept every class.
Two uses are outside what the headers can say: ``&operator==`` without a target
type is ambiguous once a second operator exists, and a class of the client's
own may convert to both (``docs/contribute/known-gaps.md``). A library template
whose instance does so is read from the source names, because CastXML does not
list one that the headers never instantiate.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model.execution_cache import memoized_property
from ..model.export_entity_name import entity_name_components
from ..model.fundamental_type import CV_QUALIFIER_TOKENS, FUNDAMENTAL_KEYWORDS
from ..model.mangled_name import itanium_scope_components
from ..model.name_decoration import itanium_structors
from ..model.source_name_table import TEMPLATE_FUNCTION, family_rows
from ..model.template_default_table import split_template_default_key
from ..model.vocabulary import ScopeOrigin
from .constructor_replacement import constructed_class
from .export_names import default_export_names
from .special_member_owner import owner_names

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.declarations import Param

__all__ = ["OperatorOperands"]

#: Itanium codes of operators no expression selects by its operands, and of
#: ``operator()``, whose address callable traits take (``&F::operator()``).
_NOT_BY_OPERANDS = frozenset({"cv", "nw", "na", "dl", "da", "cl"})
#: Operators C++20 also tries with the operands exchanged.
_REVERSIBLE = frozenset({"eq", "ne", "ss"})
#: Operators whose built-in form converts its operands to ``bool``, for which an
#: explicit conversion function counts ([conv.general]).
_CONDITIONS = frozenset({"nt", "aa", "oo"})
#: Operators with a built-in form for an object of any class.
_FOR_EVERY_OBJECT = frozenset({"ad", "cm"})

_WORD = re.compile(r"\w+")
_CONVERSION_TEMPLATE = re.compile(
    r"(?P<owner>.+)::operator (?!new\b|delete\b|co_await\b)[^(]"
)
#: Stands for a base class whose declaration, or whose arguments, are not read.
_UNREAD = "<"
#: Stands for the class templates of a conversion function Clang lists without
#: its class.
_SOME_TEMPLATE = "<>"
_NUMBER_WORDS = FUNDAMENTAL_KEYWORDS | CV_QUALIFIER_TOKENS


def _operator_code(function: Function) -> str | None:
    """The Itanium operator code (``eq``, ``cv`` for a conversion function)."""
    last = (itanium_scope_components(function.mangled) or [""])[-1]
    head, _, code = last.strip("{}").partition(":")
    return code.partition(":")[0] if head == "op" else None


def _template_of(name: str) -> str:
    """The unqualified template name of a class or of its member function."""
    return name.partition("<")[0].rpartition("::")[2]


@dataclass(frozen=True)
class _Slot:
    """What one parameter holds: the *names* of its class or enum, or a number,
    or another scalar such as a pointer. ``None`` for names means unknown."""

    names: frozenset[str] | None = frozenset()
    number: bool = False
    other: bool = False
    #: Whether an explicit conversion to ``bool`` is enough.
    condition: bool = False


@dataclass(frozen=True)
class _Sources:
    """Everything that converts to a slot. Unknown takes everything."""

    unknown: bool = False
    records: frozenset[str] = frozenset()
    enums: frozenset[str] = frozenset()
    number: bool = False
    other: bool = False


_ANYTHING = _Sources(unknown=True)
_SCALAR = _Slot(number=True, other=True)
_CONDITION = _Slot(number=True, other=True, condition=True)
_OBJECT = _Slot(None)


def _builtin(code: str) -> _Slot:
    """What the built-in operator *code* takes."""
    if code in _FOR_EVERY_OBJECT:
        return _OBJECT
    return _CONDITION if code in _CONDITIONS else _SCALAR


def _is_template_instance(function: Function) -> bool:
    name = entity_name_components(function.mangled)
    return name is not None and len(name.components) - 1 in name.template_positions


def _shared(old: _Sources, new: _Sources) -> set[str]:
    """The kinds of operand that reach both slots."""
    if old.unknown or new.unknown:
        return {"class"}
    kinds = {
        "class": old.records & new.records,
        # An enum that becomes a number for both is that number.
        "enum": old.enums & new.enums and not (old.number and new.number),
        "number": old.number and new.number,
        "other": old.other and new.other,
    }
    return {kind for kind, found in kinds.items() if found}


class _Side:
    """The conversions one release declares."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self.snapshot = snapshot
        self._sources: dict[_Slot, _Sources] = {}

    @memoized_property
    def records(self) -> dict[str, frozenset[str]]:
        """``{class: itself and every base}``, bases by their unqualified name,
        which is all CastXML records of one."""
        direct: dict[str, set[str]] = {}
        named: dict[str, set[str]] = {}
        for record in self.snapshot.declarations.types:
            name = record.qualified_name or record.name
            named.setdefault(_template_of(name), set()).add(name)
            bases = direct.setdefault(name, set())
            for fact in (record.bases_fact, record.virtual_bases_fact):
                if fact is not None and fact.value:
                    bases.update(_template_of(base) for base in fact.value)
                    if any("<" in base for base in fact.value):
                        bases.add(_UNREAD)
        closed: dict[str, frozenset[str]] = {}
        for name in direct:
            seen, pending = {_template_of(name)}, list(direct[name])
            while pending:
                base = pending.pop()
                if base not in seen:
                    seen.add(base)
                    for found in named.get(base, ("",)):
                        pending += direct.get(found, [_UNREAD])
            closed[name] = frozenset(seen)
        return closed

    @memoized_property
    def enums(self) -> frozenset[str]:
        return frozenset(
            e.qualified_name or e.name for e in self.snapshot.declarations.enums
        )

    @memoized_property
    def _member_templates(self) -> tuple[frozenset[str], frozenset[str]]:
        """The classes with a constructor template and with a conversion one."""
        constructed, converting = set(), set()
        for key in self.snapshot.cxx_template_defaults or ():
            family, name = split_template_default_key(key)
            if family != "function":
                continue
            conversion = _CONVERSION_TEMPLATE.match(name)
            if conversion:
                converting.add(_template_of(conversion["owner"]))
                continue
            owner, _, member = name.partition("(")[0].rpartition("::")
            if owner and _template_of(owner) == _template_of(member):
                constructed.add(_template_of(owner))
        return frozenset(constructed), frozenset(converting)

    def declares_template_of(self, function: Function) -> bool:
        """Whether a template of the same operator stands beside *function*: it
        took every operand until now."""
        name = entity_name_components(function.mangled)
        scope = name.components[:-1] if name is not None else ()
        operator = "::".join((*scope, function.name.rpartition("::")[2]))
        keys = map(
            split_template_default_key, self.snapshot.cxx_template_defaults or ()
        )
        return any(
            family == "function" and template.partition("(")[0] == operator
            for family, template in keys
        )

    @memoized_property
    def _constructors(self) -> dict[str, list[_Slot]]:
        """``{class: the first parameter of each converting constructor}``

        ``A(...)`` takes anything. CastXML writes it as ``A()``, so the export
        table is asked for it."""
        found: dict[str, list[_Slot]] = {}
        for symbol in default_export_names(self.snapshot) or ():
            structor = itanium_structors.decode(symbol)
            if structor and structor.kind == "C" and structor.suffix == "Ez":
                scope = itanium_scope_components(symbol) or ["", ""]
                found[scope[-2]] = [_Slot(None)]
        named = owner_names(self.snapshot)
        for function in self.snapshot.declarations.functions:
            owner = named(constructed_class(function))
            takes = function.params or function.is_variadic is True
            if owner and takes and function.is_explicit is not True:
                slot = self.slot(function.params[0]) if function.params else _Slot(None)
                if slot.names != frozenset((owner,)):
                    found.setdefault(_template_of(owner), []).append(slot)
        return found

    def _template_conversions(self) -> list[str]:
        """What the conversion functions of class templates return."""
        rows = family_rows(self.snapshot.cxx_source_names or {}, TEMPLATE_FUNCTION)
        read = map(
            json.loads, (v for k, v in rows.items() if _CONVERSION_TEMPLATE.match(k))
        )
        return [str(overload[0]) for overloads in read for overload in overloads]

    @memoized_property
    def _conversions(self) -> list[tuple[str, _Slot, bool]]:
        """``(class, what it converts to, whether only explicitly)`` of each
        conversion function."""
        found = [(owner, _Slot(None), False) for owner in self._member_templates[1]]
        found += [
            (_SOME_TEMPLATE, self._read(result, None), False)
            for result in self._template_conversions()
        ]
        for function in self.snapshot.declarations.functions:
            explicit = function.is_explicit is True
            if (
                function.mangled == function.name
                and function.origin is ScopeOrigin.PUBLIC_HEADER
                and _CONVERSION_TEMPLATE.match(f"{_SOME_TEMPLATE}::{function.name}")
            ):
                found.append(
                    (_SOME_TEMPLATE, self._read(function.return_type, None), explicit)
                )
            elif _operator_code(function) == "cv":
                fact = function.return_type_identities_fact
                names = fact.value if fact is not None and fact.is_present else None
                scope = itanium_scope_components(function.mangled) or ["", ""]
                # A template instance is spelled as its mangled arguments.
                owner = next(
                    (r for r in self.records if _mangled_as(r, scope[-2])), scope[-2]
                )
                result = self._read(function.return_type, names)
                found.append((_template_of(owner), result, explicit))
        return found

    def slot(self, param: Param) -> _Slot:
        fact = param.type_identities_fact
        names = fact.value if fact is not None and fact.is_present else None
        return self._read(param.type, names)

    def _read(self, spelling: str, names: Iterable[str] | None) -> _Slot:
        if "*" in spelling or "nullptr" in spelling:
            return _Slot(other=True)
        if names:
            return _Slot(frozenset(names))
        words = _WORD.findall(spelling)
        aliases = self.snapshot.declarations.typedefs_qualified
        for _ in aliases:
            if spelling not in aliases or _NUMBER_WORDS.issuperset(words):
                break
            spelling = aliases[spelling]
            words = _WORD.findall(spelling)
        if "*" in spelling:
            return _Slot(other=True)
        if names is not None or (words and _NUMBER_WORDS.issuperset(words)):
            # A pointer is a truth value too.
            return _Slot(number=True, other="bool" in words)
        return _Slot(None)

    def sources(self, slot: _Slot) -> _Sources:
        if slot not in self._sources:
            self._sources[slot] = self._read_sources(slot)
        return self._sources[slot]

    def _read_sources(self, slot: _Slot) -> _Sources:
        if slot.names is None or self.snapshot.cxx_template_defaults is None:
            return _ANYTHING
        records, enums = set(slot.names - self.enums), set(slot.names & self.enums)
        number, other = slot.number, slot.other
        if any("<" in name or name not in self.records for name in records):
            return _ANYTHING
        for target in list(records):
            for leaf in self.records[target]:
                if leaf == _UNREAD or leaf in self._member_templates[0]:
                    return _ANYTHING
                for taken in self._constructors.get(leaf, ()):
                    if taken.names is None:
                        return _ANYTHING
                    records |= taken.names - self.enums
                    enums |= taken.names & self.enums
                    number, other = number or taken.number, other or taken.other
        # A class converts through its own conversion function or a base's; what
        # it returns may be derived from the target.
        converting = {
            owner
            for owner, result, explicit in self._conversions
            if (slot.condition or not explicit)
            and (
                result.names is None
                or (slot.number and result.number)
                or (slot.other and result.other)
                or any(
                    name in slot.names or self._derives(name, slot.names)
                    for name in result.names
                )
            )
        }
        leaves = converting | set(map(_template_of, records))
        records |= {name for name, held in self.records.items() if held & leaves}
        records |= converting & {_SOME_TEMPLATE}
        return _Sources(
            records=frozenset(records),
            enums=self.enums if number else frozenset(enums),
            number=number,
            other=other,
        )

    def _derives(self, name: str, targets: frozenset[str]) -> bool:
        return not self.records.get(name, frozenset()).isdisjoint(
            map(_template_of, targets)
        )


def _mangled_as(record: str, component: str) -> bool:
    """Whether a mangled scope *component* (``BoxIiE``) names *record*."""
    leaf = _template_of(record)
    return "<" in record and component.startswith(f"{leaf}I")


def _named(slots: Iterable[_Slot]) -> frozenset[str] | None:
    """The classes and enums of *slots*, or ``None`` when one is unknown."""
    names: frozenset[str] = frozenset()
    for slot in slots:
        if slot.names is None:
            return None
        names |= slot.names
    return names


class OperatorOperands:
    """Which added operators no expression of the *old* release can mean."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._old, self._new = _Side(old), _Side(new)

    def of_other_types(self, original: Function, added: Iterable[Function]) -> bool:
        """Whether *original* is an operator and no operand that reached it, or
        the built-in operator, reaches one of *added*."""
        code = _operator_code(original) or "cv"
        if code in _NOT_BY_OPERANDS:
            return False
        before = [self._old.slot(p) for p in original.params]
        builtin = [_builtin(code)] * len(before)
        named = _named(before)
        if (
            not named
            or _is_template_instance(original)
            or self._old.declares_template_of(original)
        ):
            return False
        for function in added:
            after = [self._new.slot(p) for p in function.params]
            others = _named(after)
            if others is None or named & others or _is_template_instance(function):
                return False  # one of the same classes, or nobody can say
            if len(after) != len(before):
                continue  # a unary and a binary operator share no expression
            orders = [after, after[::-1]] if code in _REVERSIBLE else [after]
            if any(
                self._may_take_over(slots, order)
                for slots in (before, builtin)
                for order in orders
            ):
                return False
        return True

    def _may_take_over(self, before: Sequence[_Slot], after: Sequence[_Slot]) -> bool:
        kinds = [
            _shared(self._old.sources(was), self._new.sources(now))
            for was, now in zip(before, after, strict=True)
        ]
        if not all(kinds):
            return False
        # Without a class operand only an operator that names the enum itself is
        # a candidate. One parameter may be a member's, whose object is a class.
        return (
            len(kinds) < 2
            or any("class" in found for found in kinds)
            or any(slot.names and slot.names & self._new.enums for slot in after)
        )
