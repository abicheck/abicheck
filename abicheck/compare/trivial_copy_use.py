# SPDX-License-Identifier: Apache-2.0
"""How far a lost trivial copy reaches a binary built before it.

``std::is_trivially_copyable`` covers more than the calling convention. The
Itanium C++ ABI (1.1, "non-trivial for the purposes of calls") passes a class
by address when a copy constructor, move constructor or destructor is
non-trivial, or all of the constructors are deleted; assignment has no part in
it. So a class that only gained an assignment operator is still passed and
returned as before, and one whose convention did change breaks a caller only
where its value, or an array of it, crosses the library's boundary.

An array crosses more easily. ``new T[n]`` stores an element count before the
array exactly when the destructor is non-trivial (Itanium 2.7), so once it
stops being trivial one side allocates without the count and the other frees
with it. A pointer does not say whether it leads to one object or to the first
of many: ``void drop(T *)`` may be ``delete[]``, and so may a client do with a
``T *`` member.

Both reach every class that holds the record, as a base or as a member: it is
copied and destroyed with it. A class derived from the record may also place
its own members in the record's tail padding, and stops or starts to do so
when the record is no longer plain data; only a measured layout shows that.

``TRIVIALLY_COPYABLE_LOST`` stays a break unless the headers of both sides
show that no such crossing exists. What remains then is a source risk: a
client that copies the class with ``memcpy`` or asserts the trait.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from ..model.change_catalog.registry import Verdict
from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.mangled_name import itanium_scope_components
from ..model.vocabulary import ScopeOrigin
from .aggregate_initialization import stands_alone
from .constructor_replacement import constructed_class, copies_or_moves
from .hidden_definition import hidden_definition_compared
from .mingw_abi import itanium_pair
from .special_member_owner import owner_names

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Fact, Function, RecordType, TypeField
    from ..model.change import Change

__all__ = ["contained_records", "grade_trivially_copyable_lost"]

_WORD = re.compile(r"[\w:]+")
#: Stands for the members of an unnamed struct no producer lists.
_ANY_USE = "(?)"
_RULE = "trivially_copyable_lost.no_value_crosses"


def grade_trivially_copyable_lost(
    change: Change,
    records: tuple[RecordType, RecordType],
    sides: tuple[AbiSnapshot, AbiSnapshot],
) -> Change:
    """*change* graded ``COMPATIBLE_WITH_RISK`` when no value or array of the
    record crosses a library call under another convention."""
    # The Microsoft x64 ABI lets a user-provided assignment move a result.
    if not itanium_pair(*sides) or any(not side.from_headers for side in sides):
        return change
    now = _passed_in_registers(records[1], sides[1])
    if now is None:
        return change
    # The old record is trivially copyable: whatever constructor could copy it
    # into a call is trivial, stated or not.
    was = records[0].trivial_for_calls is not False
    holders = _paired_holders(records[0], sides)
    if any(not _layout_measured(pair, sides) for pair in holders) or (
        was is not now
        and any(
            _crosses(_value_crosses, pair, sides)
            for pair in (records, *filter(_calls_may_change, holders))
        )
    ):
        return change
    if _trivially_destroyed(records[1], sides[1]):
        reason = (
            "calls pass it as before: only assignment became non-trivial"
            if was is now
            else "no declared function takes or returns it by value"
        )
    elif any(
        _crosses(_pointer_crosses, pair, sides)
        for pair in (
            records,
            *(h for h in holders if not _provides_destructor(h[0], sides[0])),
        )
    ):
        return change
    else:
        reason = (
            "no declaration passes it by value or holds a pointer that may lead "
            "to an array of it"
        )
    change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
    change.modulation_rule = _RULE
    change.modulation_reason = reason
    change.description = (
        f"'{change.symbol}' is no longer trivially copyable; {reason}. A client "
        "that copies it with memcpy or requires std::is_trivially_copyable is affected."
    )
    return change


def _crosses(
    crosses: Callable[[RecordType, AbiSnapshot], bool],
    pair: tuple[RecordType, RecordType],
    sides: tuple[AbiSnapshot, AbiSnapshot],
) -> bool:
    return any(crosses(r, side) for r, side in zip(pair, sides, strict=True))


def _calls_may_change(holder: tuple[RecordType, RecordType]) -> bool:
    """Whether a class that holds the record may be passed another way now."""
    return (
        holder[0].trivial_for_calls is not False
        and holder[1].trivial_for_calls is not True
    )


def _layout_measured(
    holder: tuple[RecordType, RecordType], sides: tuple[AbiSnapshot, AbiSnapshot]
) -> bool:
    """Whether the layout detectors compare the class: they report a member
    that moved into, or out of, the tail padding of what it holds."""
    return all(r.size_bits is not None for r in holder) or hidden_definition_compared(
        *sides, holder[0]
    )


def _provides_destructor(record: RecordType, side: AbiSnapshot) -> bool:
    """Whether the destructor of *record* is known not to be trivial whatever
    the class holds. An inline one may be ``= default``."""
    owner = record.qualified_name or record.name
    named = owner_names(side)
    return any(
        named(_destroyed_class(f)) == owner
        and f.is_compiler_generated is not True
        and (f.is_virtual or not f.is_inline)
        for f in side.declarations.functions
    )


def _paired_holders(
    record: RecordType, sides: tuple[AbiSnapshot, AbiSnapshot]
) -> list[tuple[RecordType, RecordType]]:
    """The classes both sides define whose objects contain a *record* in the
    old release, directly or through another class."""
    new = {r.qualified_name or r.name: r for r in sides[1].declarations.types}
    old = sides[0]
    by_word: dict[str, list[RecordType]] = {}
    for candidate in old.declarations.types:
        for text in _contained(candidate):
            for word in set(_WORD.findall(text)):
                by_word.setdefault(word.rpartition("::")[2], []).append(candidate)
    found = {record.qualified_name or record.name: record}
    pending = [record]
    while pending:
        part = pending.pop()
        uses = _Uses(part, old)
        for leaf in {part.name.partition("<")[0].rpartition("::")[2], *uses.aliases}:
            for holder in by_word.get(leaf, ()):
                name = holder.qualified_name or holder.name
                if name not in found and any(
                    uses.holds(text) for text in _contained(holder)
                ):
                    found[name] = holder
                    pending.append(holder)
    return [
        (holder, new[name])
        for name, holder in found.items()
        if holder is not record and name in new
    ]


def _contained(record: RecordType) -> Iterator[str]:
    """The spelling of every base and by-value member of class type."""
    for bases in (record.bases_fact, record.virtual_bases_fact):
        if bases is not None:
            yield from bases.value or ()
    for member in record.fields:
        if _class_spelling(member) is not None:
            yield member.type
            fact = member.type_identities_fact
            if fact is not None and fact.is_present:
                yield from fact.value or ()
    yield from _embedded_types(record)


def _destroyed_class(function: Function) -> str | None:
    """The class *function* destroys: CastXML writes ``~ns::T``."""
    if function.mangled.startswith("~"):
        return function.mangled[1:]
    parts = itanium_scope_components(function.mangled)
    return "::".join(parts[:-1]) if parts and parts[-1] == "{dtor}" else None


def _passed_in_registers(
    record: RecordType, side: AbiSnapshot, depth: int = 4
) -> bool | None:
    """``trivial_for_calls``, or what the declarations prove in its place.

    CastXML alone states no calling convention, yet lists implicit members:
    a class whose copy, move and destructor are all the compiler's, and whose
    fields are scalars or such classes, is trivial for calls.
    """
    owner = record.qualified_name or record.name
    copies = destructor = provided = False
    named = owner_names(side)
    for function in side.declarations.functions:
        is_destructor = named(_destroyed_class(function)) == owner
        if not is_destructor and not (
            named(constructed_class(function)) == owner
            and copies_or_moves(function, owner)
        ):
            continue
        if function.is_compiler_generated is not True:
            provided = True
            if not function.is_inline and not function.is_deleted:
                # Clang's ``trivial_abi`` may keep it in registers; the
                # language rule, which GCC follows, does not.
                return False
        destructor, copies = destructor or is_destructor, copies or not is_destructor
    if record.trivial_for_calls is not None:
        return record.trivial_for_calls
    if record.is_trivially_copyable is True:
        return True
    if provided or not (copies and destructor and depth) or not stands_alone(record):
        return None
    parts = contained_records(record, side)
    if parts is None or not all(
        _passed_in_registers(part, side, depth - 1) for part in parts
    ):
        return None
    return True


def _trivially_destroyed(record: RecordType, side: AbiSnapshot, depth: int = 4) -> bool:
    """Whether the declarations prove the destructor of *record* trivial. One
    the class declares itself may still be ``= default``; no backend records
    that, so it proves nothing."""
    if record.is_trivially_copyable is True:
        return True
    owner = record.qualified_name or record.name
    named = owner_names(side)
    declared = [
        f for f in side.declarations.functions if named(_destroyed_class(f)) == owner
    ]
    if any(f.is_compiler_generated is not True for f in declared):
        return False
    # CastXML lists the implicit destructor too; Clang lists what is written.
    if not declared and side.ast_producer != "clang":
        return False
    parts = contained_records(record, side)
    return (
        depth > 0
        and parts is not None
        and all(_trivially_destroyed(part, side, depth - 1) for part in parts)
    )


def contained_records(record: RecordType, side: AbiSnapshot) -> list[RecordType] | None:
    """The classes a *record* object contains, bases included, by every record
    their names may mean; ``None`` when one is not resolved."""
    names: list[str] = []
    for bases in (record.bases_fact, record.virtual_bases_fact):
        if record.is_opaque or bases is None or not bases.is_present:
            return None
        names += bases.value or ()
    found: list[RecordType] = []
    for member in record.fields:
        if (core := _class_spelling(member)) is None:
            continue
        fact = member.type_identities_fact
        exact = tuple(fact.value or ()) if fact is not None and fact.is_present else ()
        names += exact if len(exact) == 1 else (core,)
    enums = {e.qualified_name or e.name for e in side.declarations.enums}
    enums |= {name.rpartition("::")[2] for name in enums}
    for name in names:
        records = [
            t for t in side.declarations.types if name in (t.qualified_name, t.name)
        ] or [
            t
            for t in side.declarations.types
            if t.name.rpartition("::")[2] == name.rpartition("::")[2]
        ]
        if not records and name not in enums:
            return None
        found += records
    return found


def _class_spelling(member: TypeField) -> str | None:
    """The class or enum name *member* is declared with; ``None``: a scalar, a
    pointer or a reference, or an array of them."""
    if member.type_abi_fact is not None and member.type_abi_fact.is_present:
        return None
    declarator = member.type.rpartition(">")[2]
    if "*" in declarator or "&" in declarator:
        return None
    words = re.sub(r"\[[^\]]*\]", "", member.type).split()
    core = " ".join(
        w
        for w in words
        if w not in ("const", "volatile", "mutable", "struct", "class", "union", "enum")
    )
    return None if is_fundamental_type_spelling(core) else core


class _Uses:
    """The ways the declarations of *side* spell *record*, typedefs resolved."""

    def __init__(self, record: RecordType, side: AbiSnapshot) -> None:
        self.side = side
        self.identity = record.qualified_name or record.name
        # With no declarator behind it the name is a value: ``optional<T>`` and
        # ``void (*)(T)`` hold one, ``const T &`` and ``T *`` do not.
        self._name = re.compile(
            rf"(?<!\w){re.escape(record.name)}(?!\w|::)(\s*(?:const\s*)?[*&])?"
        )
        # The typedefs that lead to the record, by qualified and bare name.
        self._aliases: dict[str, set[str]] = {}
        targets = side.declarations.typedefs_qualified
        reached = {a for a, t in targets.items() if self._name.search(t)}
        while reached:
            for alias in reached:
                for spelled in {alias, alias.rpartition("::")[2]} - {record.name}:
                    self._aliases.setdefault(spelled, set()).add(targets[alias])
            reached = {
                alias
                for alias, target in targets.items()
                if target not in self._aliases.get(alias, ())
                and any(word in self._aliases for word in _WORD.findall(target))
                and alias != self.identity
            }

    @property
    def aliases(self) -> frozenset[str]:
        """The unqualified typedef names that lead to the record."""
        return frozenset(alias.rpartition("::")[2] for alias in self._aliases)

    def holds(self, text: str) -> bool:
        """Whether an object of the type *text* contains the record. CastXML
        writes a base class by its bare name."""
        return self.identity == text or None in self.declarators(text)

    def declarators(self, text: str) -> list[str | None]:
        """What follows each use in *text*: ``*``, ``&``, or ``None``: a value."""
        if text == _ANY_USE:
            return [None, "*"]
        found: list[str | None] = []
        pending = [(text, 0)]
        while pending:
            current, steps = pending.pop()
            word = next(
                (w for w in _WORD.finditer(current) if w[0] in self._aliases), None
            )
            if word is None or steps > 8:
                uses = self._name.finditer(current)
                found += [use[1] and use[1][-1] for use in uses]
                continue
            before, after = current[: word.start()], current[word.end() :]
            pending += [
                (before + target + after, steps + 1)
                for target in sorted(self._aliases[word[0]])
            ]
        return found

    def in_signatures(self) -> Iterator[tuple[list[str | None], bool]]:
        """``(declarators, whether the type is a pointer)`` for every parameter
        and result that names the record."""
        for spelling, depth, fact in _signature_types(self.side):
            found = self.declarators(spelling)
            named = fact is not None and self.identity in (fact.value or ())
            if found or named:
                yield found, depth > 0


def _value_crosses(record: RecordType, side: AbiSnapshot) -> bool:
    """Whether a function *side* declares may hand over a value of *record*."""
    uses = _Uses(record, side)
    return any(
        None in found or not (found or pointer)
        for found, pointer in uses.in_signatures()
    ) or any(
        "(" in text and None in uses.declarators(text) for text in _data_types(side)
    )


def _pointer_crosses(record: RecordType, side: AbiSnapshot) -> bool:
    """Whether a declaration of *side* holds a pointer to *record*, or uses it
    in a way that is not resolved: either may lead to an array."""
    uses = _Uses(record, side)
    return any(
        pointer or not found or set(found) != {"&"}
        for found, pointer in uses.in_signatures()
    ) or any("*" in uses.declarators(text) for text in _data_types(side))


def _signature_types(
    side: AbiSnapshot,
) -> Iterator[tuple[str, int, Fact[tuple[str, ...]] | None]]:
    for function in side.declarations.functions:
        if function.is_compiler_generated is True:
            continue
        for param in function.params:
            yield param.type, param.pointer_depth, param.type_identities_fact
        yield (
            function.return_type,
            function.return_pointer_depth,
            function.return_type_identities_fact,
        )


def _data_types(side: AbiSnapshot) -> Iterator[str]:
    """The types of typedefs, variables and members, callbacks among them."""
    declarations = side.declarations
    yield from declarations.typedefs_qualified.values()
    yield from (variable.type for variable in declarations.variables)
    for record in declarations.types:
        yield from (member.type for member in record.fields)
        yield from _embedded_types(record)


def _embedded_types(record: RecordType) -> Iterator[str]:
    """The types of the members of the unnamed structs *record* declares its own
    members with. Clang lists none for an array of such a struct."""
    shapes = record.embedded_aggregates or {}
    for shape in shapes.values():
        for part in shape.members:
            yield _ANY_USE if _unnamed(part.type) else part.type
    if record.origin is not ScopeOrigin.SYSTEM_HEADER and any(
        member.name not in shapes and _unnamed(member.type) for member in record.fields
    ):
        yield _ANY_USE


def _unnamed(spelling: str) -> bool:
    """Clang says ``struct (unnamed ...)``, CastXML writes no name at all."""
    return "(unnamed" in spelling or not _WORD.search(spelling.partition("[")[0])
