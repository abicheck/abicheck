# SPDX-License-Identifier: Apache-2.0
"""Whether two record members of different names are proved to hold one type.

Reading a removed and an added member as one renamed member says that built
clients are safe, so it needs a proof that the bytes mean the same. Equal
spellings are none: CastXML drops a namespace (``a::T`` and ``b::T`` are both
``T``), a typedef may have been given another target, and an unnamed struct has
no spelling at all.

The proof is the resolved identity of the member where the producer recorded
one, and otherwise that every name in the spelling has exactly one meaning on
each side, the same. Unnamed structs are compared member by member, and their
offsets must be forced: no producer records them, and an alignment attribute
inside may have moved a member.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from ..model import canonicalize_type_name
from ..model.abi_fundamental import Indirection
from ..model.aggregate_spelling import UNNAMED_ENUM, parse_aggregate
from ..model.c_array_declarators import fixed_array
from ..model.entities import TypeField
from ..model.execution_cache import memoized_property
from ..model.fundamental_type import CV_QUALIFIER_TOKENS, FUNDAMENTAL_KEYWORDS
from .nameless_spelling import is_nameless
from .short_names import RenamedTypes

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.abi_fundamental import AbiFundamental
    from ..model.entities import EmbeddedAggregate, RecordType

__all__ = [
    "INTEGER_BITS",
    "Member",
    "MemberTypes",
    "SameType",
    "identities",
    "offsets_are_forced",
    "room_from",
    "same_spelling",
    "type_abi",
]


class Member(Protocol):
    """The part of a record member both record models state."""

    @property
    def name(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def bitfield_bits(self) -> int | None: ...


SameType = Callable[[Member, Member], bool]

_NAME = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
_NO_TYPE = (
    FUNDAMENTAL_KEYWORDS
    | CV_QUALIFIER_TOKENS
    | {"struct", "class", "union", "enum", "mutable", "noexcept"}
)
_DEPTH = 8

#: The widths C and C++ fix, or every supported target agrees on.
INTEGER_BITS = {
    "char": 8,
    "signed char": 8,
    "unsigned char": 8,
    "int8_t": 8,
    "uint8_t": 8,
    "short": 16,
    "unsigned short": 16,
    "int16_t": 16,
    "uint16_t": 16,
    "int": 32,
    "unsigned int": 32,
    "int32_t": 32,
    "uint32_t": 32,
    "long long": 64,
    "unsigned long long": 64,
    "int64_t": 64,
    "uint64_t": 64,
}
_BITS = {**INTEGER_BITS, "float": 32, "double": 64}


def type_abi(member: Member) -> AbiFundamental | None:
    """The producer's classification of a scalar or pointer *member*."""
    fact = member.type_abi_fact if isinstance(member, TypeField) else None
    return fact.value if fact is not None and fact.is_present else None


def identities(member: Member) -> tuple[str, ...] | None:
    """The records and enums the producer says *member*'s type names."""
    fact = member.type_identities_fact if isinstance(member, TypeField) else None
    return tuple(fact.value or ()) if fact is not None and fact.is_present else None


def _type_names(spelling: str) -> list[str]:
    """The names *spelling* uses that the language does not define."""
    # ``decltype(nullptr)`` is the one spelling of a type without a name.
    spelling = spelling.replace("decltype(nullptr)", "")
    return [n for n in _NAME.findall(spelling) if n not in _NO_TYPE]


def _leaf(name: str) -> str:
    return name.rpartition("::")[2]


def same_spelling(old: Member, new: Member) -> bool:
    """One spelling and width: no proof of one type, only what is left to go by
    where no declarations are at hand."""
    return old.bitfield_bits == new.bitfield_bits and canonicalize_type_name(
        old.type
    ) == canonicalize_type_name(new.type)


class _Side:
    """What the names in one snapshot's declarations mean."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self._declarations = snapshot.declarations
        # Without a namespace, a name CastXML left bare is the whole name.
        self.bare_names_are_whole = (
            snapshot.ast_producer != "castxml" or snapshot.language_profile == "c"
        )

    @memoized_property
    def _by_leaf(self) -> dict[str, dict[str, str | RecordType | None]]:
        """``{leaf: {qualified name: typedef target, record, or None}}``."""
        found: dict[str, dict[str, str | RecordType | None]] = {}
        d = self._declarations
        for alias, target in d.typedefs_qualified.items():
            found.setdefault(_leaf(alias), {})[alias] = target
        for enum in d.enums:
            key = enum.qualified_name or enum.name
            found.setdefault(_leaf(key), {})[key] = None
        for record in d.types:
            key = record.qualified_name or record.name
            found.setdefault(_leaf(key), {})[key] = record
        return found

    def meanings(self, name: str) -> dict[str, str | RecordType | None]:
        declared = self._by_leaf.get(_leaf(name), {})
        if "::" in name and name in declared:
            return {name: declared[name]}
        return {
            key: value
            for key, value in declared.items()
            if key == name or key.endswith(f"::{name}")
        }

    def names_class(self, target: str | RecordType | None) -> bool:
        """Whether a typedef of *target* is certain to name a class itself, not
        a pointer to it, an array of it or a number."""
        if not isinstance(target, str):
            return False
        head, arguments, tail = target.partition("<")
        if tail.rpartition(">")[2].strip() or not _NAME.fullmatch(head.strip()):
            return False
        found = self.meanings(head.strip()).values()
        return bool(arguments or found) and not any(
            value is None or isinstance(value, str) for value in found
        )

    def bits(self, member: Member) -> int | None:
        """The size of *member*'s type, when it is certain."""
        if member.bitfield_bits is not None:
            return None
        if (fact := type_abi(member)) is not None:
            return fact.size * 8
        spelling, count = member.type, 1
        if (array := fixed_array(spelling)) is not None:
            spelling, count = array
        bits = _BITS.get(canonicalize_type_name(spelling))
        if bits is None and _NAME.fullmatch(spelling.strip()):
            meanings = [*self.meanings(spelling.strip()).values()]
            record = meanings[0] if len(meanings) == 1 else None
            bits = getattr(record, "size_bits", None)
        return bits * count if bits is not None else None


def offsets_are_forced(sizes: Iterable[int | None], extent: int | None) -> bool:
    """Whether members of *sizes*, declared in this order, fill *extent* and so
    can start nowhere but one behind the other."""
    known = list(sizes)
    if len(known) <= 1:
        return True
    return None not in known and sum(s or 0 for s in known) == extent


def room_from(start: int | None, record: RecordType) -> int | None:
    """The bits from *start* to the next member of *record*, or to its end."""
    if start is None:
        return None
    later = [
        f.offset_bits
        for f in record.fields
        if f.offset_bits is not None and f.offset_bits > start
    ]
    end = min(later, default=record.size_bits)
    return None if end is None else end - start


@dataclass(frozen=True)
class _Owners:
    """The two records whose members are compared."""

    types: MemberTypes
    before: RecordType
    after: RecordType

    def __call__(self, old: Member, new: Member) -> bool:
        shapes = [
            (record.embedded_aggregates or {}).get(member.name)
            for record, member in ((self.before, old), (self.after, new))
        ]
        if shapes[0] is None and shapes[1] is None:
            return self.types.same(old, new)
        if shapes[0] is None or shapes[1] is None or "]" in old.type + new.type:
            return False
        starts = [
            m.offset_bits if isinstance(m, TypeField) else None for m in (old, new)
        ]
        return self._same_shape(shapes[0], shapes[1], starts)

    def _same_shape(
        self, old: EmbeddedAggregate, new: EmbeddedAggregate, starts: list[int | None]
    ) -> bool:
        if not self.types.same_members(old, new):
            return False
        # Every member of a union starts at its first byte. One of a struct may
        # be aligned further than its type asks for.
        return old.kind == "union" or all(
            offsets_are_forced(map(side.bits, shape.members), room_from(start, record))
            for record, side, shape, start in (
                (self.before, self.types.old, old, starts[0]),
                (self.after, self.types.new, new, starts[1]),
            )
        )


class MemberTypes:
    """The proof for members of two snapshots, or of two records in them."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self.snapshots = old, new
        self.old, self.new = _Side(old), _Side(new)
        self.renamed = RenamedTypes(old, new)

    def within(self, before: RecordType, after: RecordType) -> SameType:
        """:meth:`same` for members of *before* and *after*, which also reads
        the unnamed records they declare."""
        return _Owners(self, before, after)

    def same(self, old: Member, new: Member) -> bool:
        if not same_spelling(old, new):
            return False
        shapes = parse_aggregate(old.type), parse_aggregate(new.type)
        if shapes[0] is not None and shapes[1] is not None:
            # A nested unnamed record is written out by its members.
            (was, outside), (now, still) = shapes[0], shapes[1]
            return outside == still and self.same_members(was, now)
        facts = type_abi(old), type_abi(new)
        if None not in facts and facts[0] != facts[1]:
            return False
        if isinstance(old, TypeField) and isinstance(new, TypeField):
            if (facts[0] is None) is not (facts[1] is None):
                return False  # a pointer or a number on one side only
        before, after = identities(old), identities(new)
        if before and after and before != after:
            return False
        if (
            facts[0] is not None
            and facts[0] == facts[1]
            and facts[0].indirection is Indirection.NONE
            and not (before or after)
        ):
            return True  # one arithmetic type, whatever its name
        resolved = before if before and before == after else ()
        return self._names_agree(old.type, new.type, resolved, _DEPTH)

    def same_members(self, old: EmbeddedAggregate, new: EmbeddedAggregate) -> bool:
        """Whether two unnamed records declare the same members in order."""
        return (
            old.kind == new.kind
            and [m.name for m in old.members] == [m.name for m in new.members]
            and all(map(self.same, old.members, new.members))
        )

    def _names_agree(
        self, old: str, new: str, resolved: Sequence[str], depth: int
    ) -> bool:
        # A type no producer had a name for proves nothing.
        # The constants of an unnamed enum are compared on their own.
        if not depth or any(
            is_nameless(text.replace(UNNAMED_ENUM, "enum")) for text in (old, new)
        ):
            return False
        names = _type_names(old), _type_names(new)
        if [*map(_leaf, names[0])] != [*map(_leaf, names[1])]:
            return False
        known = {_leaf(n) for text in resolved for n in _type_names(text)}
        return all(
            _leaf(was) in known or self._one_meaning(was, now, resolved, depth)
            for was, now in zip(*names, strict=True)
        )

    def _one_meaning(
        self, old: str, new: str, resolved: Sequence[str], depth: int
    ) -> bool:
        before, after = self.old.meanings(old), self.new.meanings(new)
        if not before and not after:
            # Declared by neither side: a system type. Its name says which one
            # when a producer resolved it or wrote it in full.
            return old == new and all(
                bool(resolved) or "::" in old or side.bare_names_are_whole
                for side in (self.old, self.new)
            )
        if before.keys() != after.keys():
            return False
        if len(before) != 1:
            # ``std::string`` or ``std::pmr::string``: where each of them names
            # a class, the resolved identity says which class it is.
            return (
                bool(resolved)
                and all(map(self.old.names_class, before.values()))
                and before == after
            )
        (was,), (now,) = before.values(), after.values()
        if not isinstance(was, str) or not isinstance(now, str):
            return type(was) is type(now)
        if _type_names(was) == _type_names(now) == [_leaf(old)]:
            return True  # ``typedef struct T T`` of a record no side defines
        return canonicalize_type_name(was) == canonicalize_type_name(
            now
        ) and self._names_agree(was, now, resolved, depth - 1)
