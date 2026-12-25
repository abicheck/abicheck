# SPDX-License-Identifier: Apache-2.0
"""Members of a class that only the library's own code can use, by debug info.

A private member is named by its class, by nested classes and by friends. When
the library defines and exports every member function of a class, no client
holds a copy of such code, so a change behind a private pointer or in a private
nested type stays in the library. Debug info does not record friends or member
templates, which could hold one; the finding is therefore reported as a risk and
never dropped. With headers ``policy/unused_private_members`` decides instead.

A nested type that a source file defines is known by name only to the clients of
the header that has its class. They hold pointers to it, whatever its access.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping

from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.assembled import API_BREAK_KINDS, BREAKING_KINDS
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.execution_cache import memoized_property
from ..model.resolved_type import (
    FIELD_SLOT,
    LIBRARY_BODIES_SLOT,
    PRIVATE_TYPE_SLOT,
    RETURN_SLOT,
    SOURCE_TYPE_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
)
from ..model.vocabulary import AccessLevel

__all__ = ["nested_type_names", "qualify_private_members"]

LIBRARY_ONLY_RULE = "private-member-used-by-library-code-only"
LIBRARY_ONLY_REASON = (
    "the member is private and the library exports every function of its class; "
    "debug info does not say whether the class has friends or member templates "
    "that a client compiles"
)
INLINE_USE_RULE = "private-type-inline-use-unknown"
INLINE_USE_REASON = (
    "no declaration of the library names the type, and it is private or of "
    "unknown access; its class may have an inline function or a friend that "
    "uses it, which debug info does not say"
)
SOURCE_TYPE_RULE = "nested-type-defined-in-source-file"
SOURCE_TYPE_REASON = (
    "a header declares the class and a source file defines the nested type, so "
    "a client sees no definition of it unless that file is distributed"
)
PRIVATE_CONSTRUCTOR_RULE = "private-constructor-explicit"
PRIVATE_CONSTRUCTOR_REASON = (
    "only members and friends of the class can call a private constructor, so "
    "no other source could convert through it"
)

_WORD = re.compile(r"[A-Za-z_]\w*")

#: The class that holds a slot, whether the slot is private, how its type is
#: written, and the type without aliases when the debug info resolved it.
_Use = tuple[str, bool, str, str | None]


class _Side:
    """What one snapshot's debug info says about private members."""

    def __init__(self, snap: AbiSnapshot) -> None:
        self.snap = snap
        self.slots: Mapping[str, str] = snap.resolved_slot_types or {}
        self.records = {t.qualified_name or t.name: t for t in snap.declarations.types}
        self._others = {
            *(e.qualified_name or e.name for e in snap.declarations.enums),
            *snap.declarations.typedefs,
        }

    def declares(self, name: str) -> bool:
        return name in self.records or name in self._others

    def defined_in_source(self, name: str) -> bool:
        """Whether *name* is, or is nested in, a type of a source file."""
        while name:
            if slot_key(SOURCE_TYPE_SLOT, name) in self.slots:
                return True
            name = name.rpartition("::")[0]
        return False

    def library_bodies(self, owner: str) -> bool:
        return slot_key(LIBRARY_BODIES_SLOT, owner) in self.slots

    def access_of(self, name: str) -> str | None:
        """``private`` or ``unknown`` for a nested type that is not public."""
        return self.slots.get(slot_key(PRIVATE_TYPE_SLOT, name))

    @memoized_property
    def _by_word(self) -> Mapping[str, list[_Use]]:
        """The slots by each identifier in the type they are spelled with."""
        found: dict[str, list[_Use]] = {}
        for use in self._uses():
            spelled = use[2] if use[3] is None else use[3]
            for word in set(_WORD.findall(spelled)):
                found.setdefault(word, []).append(use)
        return found

    def _uses(self) -> Iterator[_Use]:
        """``(owner, private, spelling, resolved type)`` of each declared slot."""
        found = self.snap.declarations
        for name, record in self.records.items():
            for field in record.fields:
                private = field.access == AccessLevel.PRIVATE
                key = slot_key(FIELD_SLOT, name, field.name)
                yield name, private, field.type, self.slots.get(key)
        for function in found.functions:
            private = function.access == AccessLevel.PRIVATE
            types = [(RETURN_SLOT, function.return_type)]
            types += [
                (parameter_slot(i), p.type) for i, p in enumerate(function.params)
            ]
            for slot, spelling in types:
                text = self.slots.get(slot_key(slot, function.mangled))
                yield "", private, spelling, text
        for variable in found.variables:
            text = self.slots.get(slot_key(VARIABLE_SLOT, variable.mangled))
            yield "", False, variable.type, text
        for alias, target in found.typedefs.items():
            # A slot written with a private alias shows the type it names.
            if self.access_of(alias) != "private":
                yield "", False, target, None

    def uses_of(self, name: str) -> Iterator[tuple[str, bool, str]]:
        """``(owner, private, text)`` of the slots that name the type *name*."""
        leaf = name.rpartition("::")[2]
        spelled = re.compile(rf"(?<![\w:]){re.escape(name)}(?![\w<]|::)")
        for owner, private, spelling, text in self._by_word.get(leaf, ()):
            if text is None:
                yield owner, False, spelling  # which type it names is unknown
            elif spelled.search(text):
                yield owner, private, text

    def kept_in_library(self, name: str, owner: str) -> bool:
        """Whether only private pointers of *owner* and its private nested types
        lead to *name*. A record held by value is copied with its owner."""
        for user, private, text in self.uses_of(name):
            nested = user != owner and self._private_within(user, owner)
            if nested or (user == "" and private):
                continue
            by_value = name in self.records and not text.endswith("*")
            if user != owner or not private or by_value:
                return False
        return True

    def _private_within(self, name: str, owner: str) -> bool:
        while name.startswith(f"{owner}::"):
            if self.access_of(name) == "private":
                return True
            name = name.rpartition("::")[0]
        return False


def _private_subject(
    change: Change, sides: Collection[_Side]
) -> tuple[str, str] | None:
    """The private nested type *change* is about, and its class."""
    name = change.symbol or ""
    while name:
        for side in sides:
            if side.access_of(name) is not None:
                return name, name.rpartition("::")[0]
        name = name.rpartition("::")[0]
    return None


def _declares_subject(side: _Side, change: Change) -> bool:
    """Whether *side* has the type *change* is about, or its member."""
    name = change.symbol or ""
    return side.declares(name) or side.declares(name.rpartition("::")[0])


def _private_pointer(change: Change, old: _Side, new: _Side) -> bool:
    """Whether *change* only gives a private pointer of a class a new target."""
    if change.kind is not ChangeKind.TYPE_FIELD_TYPE_CHANGED or not change.field_name:
        return False
    for side in (old, new):
        record = side.records.get(change.symbol)
        text = side.slots.get(
            slot_key(FIELD_SLOT, change.symbol, change.field_name), ""
        )
        if (
            record is None
            or not side.library_bodies(change.symbol)
            or not text.endswith("*")
            or text.endswith("::*")
            or not any(
                f.name == change.field_name and f.access == AccessLevel.PRIVATE
                for f in record.fields
            )
        ):
            return False
    return True


def _qualify(change: Change, verdict: Verdict, rule: str, reason: str) -> None:
    change.effective_verdict = verdict
    change.modulation_rule = rule
    change.modulation_reason = reason


def _qualify_one(change: Change, old: _Side, new: _Side) -> None:
    risk = Verdict.COMPATIBLE_WITH_RISK
    if change.kind is ChangeKind.CTOR_EXPLICIT_ADDED:
        constructor = old.snap.function_map.get(change.symbol)
        if constructor is not None and constructor.access == AccessLevel.PRIVATE:
            _qualify(
                change,
                Verdict.COMPATIBLE,
                PRIVATE_CONSTRUCTOR_RULE,
                PRIVATE_CONSTRUCTOR_REASON,
            )
        return
    if _private_pointer(change, old, new):
        _qualify(change, risk, LIBRARY_ONLY_RULE, LIBRARY_ONLY_REASON)
        return
    stating = [side for side in (old, new) if _declares_subject(side, change)]
    if stating and all(s.defined_in_source(change.symbol) for s in stating):
        _qualify(change, risk, SOURCE_TYPE_RULE, SOURCE_TYPE_REASON)
        return
    subject = _private_subject(change, (old, new))
    if subject is None:
        return
    name, owner = subject
    access = {side.access_of(name) for side in (old, new) if side.declares(name)}
    if None in access:
        return  # public on one side
    if access == {"private"} and all(s.library_bodies(owner) for s in (old, new)):
        if all(side.kept_in_library(name, owner) for side in (old, new)):
            _qualify(change, risk, LIBRARY_ONLY_RULE, LIBRARY_ONLY_REASON)
    elif not any(next(side.uses_of(name), None) for side in (old, new)):
        _qualify(change, risk, INLINE_USE_RULE, INLINE_USE_REASON)


def qualify_private_members(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Grade changes to private members by who can use them; annotates only."""
    if old.from_headers or new.from_headers:
        return
    sides = _Side(old), _Side(new)
    if not all(side.slots for side in sides):
        return
    for change in changes:
        if change.effective_verdict is None and (
            change.kind in BREAKING_KINDS or change.kind in API_BREAK_KINDS
        ):
            _qualify_one(change, *sides)


def nested_type_names(
    snap: AbiSnapshot, reached: Collection[str], seen: Collection[str]
) -> list[str]:
    """The types nested in the classes *reached* that a client can have used,
    without those already *seen*.

    Without headers a nested type counts by its class: a client that includes
    the class sees the type. Who can use a private one is the business of
    :func:`qualify_private_members`.
    """
    if snap.from_headers or not snap.resolved_slot_types:
        return []
    found = snap.declarations
    records = {r.qualified_name or r.name for r in found.types}
    declared = records | {e.qualified_name or e.name for e in found.enums}
    return [
        name
        for name in declared
        if (outer := name.rpartition("::")[0]) in records
        and outer in reached
        and name not in seen
    ]
