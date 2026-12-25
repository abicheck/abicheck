# SPDX-License-Identifier: Apache-2.0
"""One alias name that means two types.

``T get()`` keeps its spelling when the release moves the function from the
scope of ``p::T`` to that of ``q::T``, declares a nearer ``T``, or points a
using-declaration at another one. CastXML also writes ``p::T`` and ``q::T`` as
``T``. No spelling comparison sees such a change, but the frontend records what
the slot resolved to: the size and encoding of a fundamental type, or the one
record or enum it names.

A typedef that both releases declare and that changed its target is reported on
the typedef, so a slot that names it is not reported again. An alias in a class
template is different: that finding is graded as a source change, because the
slots that use the alias are compared on their own.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from ..model.abi_fundamental import AbiFundamental, Indirection, abi_equivalent
from ..model.fact import Fact
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import TEMPLATE_CLASS, family_rows
from ..model.specialization_spelling import split_top_level
from ..name_classification import canonicalize_type_name
from .short_names import RenamedTypes
from .typedef_spelling_keys import (
    TypedefSpellingIndex,
    typedef_spelling_index,
    typedef_target,
)
from .typedef_type_identity import ARITHMETIC, TAGS

__all__ = ["AliasMeanings", "Meaning"]

_NAME = re.compile(r"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
_KEYWORDS = ARITHMETIC | TAGS | {"class", "const", "volatile", "typename"}
#: A deduced type is compared by its own detector, and these entities have a
#: name that depends on where they are written.
_DEDUCED = re.compile(r"\b(?:auto|decltype|typeof|__typeof__)\b")
_UNNAMED = re.compile(r"[({@$?]|\b(?:lambda|unnamed|anonymous)\b")


class Meaning(NamedTuple):
    """One side's spelling of a slot and what the frontend resolved it to."""

    spelling: str
    identities: Fact[tuple[str, ...]] | None
    abi: Fact[AbiFundamental] | None

    def value(self) -> AbiFundamental | None:
        """The recorded fundamental type, unless the slot holds an address."""
        fact = self.abi
        if fact is None or not fact.is_present or fact.value is None:
            return None
        return fact.value if fact.value.indirection is Indirection.NONE else None

    def entity(self) -> str | None:
        """The one record or enum; ``None`` when unknown or without a name."""
        fact = self.identities
        if fact is None or not fact.is_present or len(fact.value or ()) != 1:
            return None
        (name,) = fact.value or ("",)
        return None if _UNNAMED.search(name) else name


def _names(spelling: str) -> list[str]:
    return [name for name in _NAME.findall(spelling) if name not in _KEYWORDS]


def _path(name: str) -> list[str]:
    return [*map(canonicalize_type_name, split_top_level(name, "::"))]


def _described(value: AbiFundamental) -> str:
    lanes = f"{value.lanes} x " if value.lanes else ""
    return f"{lanes}{value.size}-byte {value.encoding.value}"


class AliasMeanings:
    """Both sides' alias names, for one comparison."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._sides = old, new
        self._indexes: tuple[TypedefSpellingIndex, TypedefSpellingIndex] | None = None
        self._templates: frozenset[str] = frozenset()
        #: Two frontends write one record's name in two ways.
        self._one_producer = old.ast_producer == new.ast_producer
        self.renamed = RenamedTypes(old, new)

    def change(self, old: Meaning, new: Meaning) -> tuple[str, str] | None:
        """Both spellings with their types when one spelling names two types."""
        if _DEDUCED.search(old.spelling) or canonicalize_type_name(
            old.spelling
        ) != canonicalize_type_name(new.spelling):
            return None
        names = _names(old.spelling)
        one, other = old.entity(), new.entity()
        if one is not None and other is not None and _path(one) == _path(other):
            return None  # an edit of the enum or record is reported on it
        before, after = old.value(), new.value()
        if before is not None and after is not None:
            if abi_equivalent(before, after):
                return None
            types = _described(before), _described(after)
        else:
            if one is None or other is None or not self._one_producer:
                return None
            if self.renamed.one_type(one, other):
                return None
            types = one, other
        if not names or self._reported(names):
            return None
        return f"{old.spelling} ({types[0]})", f"{new.spelling} ({types[1]})"

    def _reported(self, names: list[str]) -> bool:
        """Whether a name leads to a typedef that has a finding of its own."""
        if self._indexes is None:
            old, new = self._sides
            self._indexes = typedef_spelling_index(old), typedef_spelling_index(new)
            self._templates = frozenset(
                name
                for side in self._sides
                for name in family_rows(side.cxx_source_names or {}, TEMPLATE_CLASS)
            )
        pending, seen = list(names), set(names)
        while pending:
            name = pending.pop().removeprefix("::")
            keys = [set(index.keys_for(name)) for index in self._indexes]
            for key in keys[0] & keys[1]:
                targets = [typedef_target(side, key) for side in self._sides]
                owner = key.rpartition("::")[0]
                if targets[0] != targets[1]:
                    if "<" not in owner and owner not in self._templates:
                        return True
                    continue
                found = {*_names(targets[0])} - seen
                seen |= found
                pending += sorted(found)
        return False
