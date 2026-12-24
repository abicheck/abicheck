# SPDX-License-Identifier: Apache-2.0
"""Which record or enum each DWARF type slot names, by its qualified name.

A slot's spelling is the bare name (``Cache *``), which cannot say which
``Cache`` when two namespaces hold one. The DIE it refers to can. The walk
already knows every type DIE's scope, so it notes each name here as it passes,
each slot notes its target, and :meth:`TypeIdentities.finalize` joins the two
once every unit is read: a slot is often read before the type it names.
"""

from __future__ import annotations

from typing import Any

from ..model import AccessLevel, Fact
from ..model.entities import (
    DirectBase,
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    RecordType,
)
from ..model.specialization_spelling import split_top_level
from .dwarf_access import access_from_dwarf, default_member_access_for_tag
from .dwarf_refs import resolve_die_ref

__all__ = [
    "TypeIdentities",
    "default_member_access",
    "embedded_aggregate",
    "embedded_aggregates",
]

_WRAPPERS = frozenset(
    {
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
        "DW_TAG_atomic_type",
        "DW_TAG_pointer_type",
        "DW_TAG_reference_type",
        "DW_TAG_rvalue_reference_type",
        "DW_TAG_array_type",
        "DW_TAG_typedef",
    }
)
_RECORD_TAGS = frozenset(
    {"DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"}
)
_NAMED_TAGS = _RECORD_TAGS | {"DW_TAG_enumeration_type"}
_MAX_LAYERS = 16

#: A slot that names no record or enum (a fundamental, a function type).
_NOTHING = -1


def _attribute(die: Any, name: str, default: int = 0) -> int:
    attr = die.attributes.get(name)
    return default if attr is None or not isinstance(attr.value, int) else attr.value


def _named(die: Any) -> bool:
    return "DW_AT_name" in die.attributes


class TypeIdentities:
    """One dump's type names by DIE, and the slots waiting for them."""

    def __init__(self) -> None:
        self._names: dict[int, str] = {}
        self._targets: dict[int, int | None] = {}
        self._slots: list[tuple[Any, str, int]] = []
        self._bases: list[tuple[RecordType, list[tuple[int, bool, AccessLevel]]]] = []

    def name(self, die: Any, qualified: str) -> None:
        """Record that *die* declares or defines *qualified* (first name wins:
        an unnamed type answers to the first alias that names it)."""
        self._names.setdefault(die.offset, qualified)

    def slot(self, owner: Any, fact: str, die: Any, cu: Any) -> None:
        """Fill *owner*'s *fact* with what *die*'s ``DW_AT_type`` names."""
        target = self._target(die, cu)
        if target is not None:
            self._slots.append((owner, fact, target))

    def _target(self, die: Any, cu: Any) -> int | None:
        """The offset of the named type behind *die*'s type; ``None``: unknown."""
        passed: list[int] = []
        found: int | None = None
        for _ in range(_MAX_LAYERS):
            if "DW_AT_type" not in die.attributes:
                found = _NOTHING  # void
                break
            try:
                die = resolve_die_ref(die, "DW_AT_type", cu)
            except Exception:  # noqa: BLE001 - an unreadable type is unknown
                break
            if die.offset in self._targets:
                found = self._targets[die.offset]
                break
            passed.append(die.offset)
            if die.tag not in _WRAPPERS:
                found = die.offset if die.tag in _NAMED_TAGS else _NOTHING
                break
        for offset in passed:
            self._targets[offset] = found
        return found

    def of_bases(self, record: RecordType, die: Any, children: Any, cu: Any) -> None:
        """Note *record*'s direct bases, with the access each one states."""
        found: list[tuple[int, bool, AccessLevel]] = []
        for child in children if children is not None else die.iter_children():
            if child.tag != "DW_TAG_inheritance":
                continue
            target = self._target(child, cu)
            if target is None or target == _NOTHING:
                return
            default = default_base_access(die, cu)
            access = access_from_dwarf(
                _attribute(child, "DW_AT_accessibility"), default
            )
            virtual = _attribute(child, "DW_AT_virtuality") > 0
            found.append((target, virtual, access))
        if found:
            self._bases.append((record, found))

    def finalize(self) -> None:
        """Turn every noted target into the name the walk gave it."""
        for owner, fact, target in self._slots:
            if target == _NOTHING:
                setattr(owner, fact, Fact.present(()))
            elif target in self._names:
                setattr(owner, fact, Fact.present((self._names[target],)))
        for record, bases in self._bases:
            if any(target not in self._names for target, _, _ in bases):
                continue
            direct = tuple(
                DirectBase(self._names[target], virtual, access.value)
                for target, virtual, access in bases
            )
            record.cxx_direct_bases_fact = Fact.present(direct)
            record.base_access_fact = Fact.present(
                {split_top_level(b.identity, "::")[-1]: b.access for b in direct}
                if len({base.identity for base in direct}) == len(direct)
                else {}
            )


def _gnu_dwarf2(cu: Any) -> bool:
    if cu is None or cu.header.get("version", 4) != 2:
        return False
    producer = cu.get_top_DIE().attributes.get("DW_AT_producer")
    text = b"" if producer is None else producer.value
    return b"GNU" in (text if isinstance(text, bytes) else str(text).encode())


def default_base_access(die: Any, cu: Any) -> AccessLevel:
    """The access of a base whose DIE states none.

    The language default of the deriving class, except that GCC follows
    DWARF 2's own rule there: private for every base.
    """
    if die.tag == "DW_TAG_class_type" or _gnu_dwarf2(cu):
        return AccessLevel.PRIVATE
    return AccessLevel.PUBLIC


def default_member_access(tag: str, cu: Any) -> AccessLevel:
    """The access of a member whose DIE states none.

    The language default of the enclosing class, except that GCC writes
    ``private`` out in DWARF 2 and leaves ``public`` implicit everywhere.
    """
    access = default_member_access_for_tag(tag)
    if access is AccessLevel.PRIVATE and _gnu_dwarf2(cu):
        return AccessLevel.PUBLIC
    return access


def _unnamed_record(die: Any, cu: Any) -> tuple[Any, str] | None:
    """``(record, declarator)`` when *die*'s type is an unnamed record, possibly
    behind arrays, pointers or qualifiers (never behind a typedef: that name
    is the type's own)."""
    declarator = ""
    for _ in range(_MAX_LAYERS):
        if "DW_AT_type" not in die.attributes:
            return None
        try:
            die = resolve_die_ref(die, "DW_AT_type", cu)
        except Exception:  # noqa: BLE001 - an unreadable type is unknown
            return None
        if die.tag in _RECORD_TAGS:
            return None if _named(die) else (die, declarator)
        if die.tag == "DW_TAG_typedef" or die.tag not in _WRAPPERS:
            return None
        if die.tag == "DW_TAG_pointer_type":
            declarator = f" *{declarator}"
        elif die.tag == "DW_TAG_array_type":
            declarator = f"{declarator} []"
    return None


def _shape(record: Any, cu: Any, spell: Any, depth: int) -> EmbeddedAggregate | None:
    members = []
    for child in record.iter_children():
        if child.tag != "DW_TAG_member":
            continue
        name = child.attributes.get("DW_AT_name")
        if name is None or depth > _MAX_LAYERS:
            return None
        text = name.value
        inner = _unnamed_record(child, cu)
        if inner is None:
            spelling = spell(child)
        else:
            nested = _shape(inner[0], cu, spell, depth + 1)
            if nested is None:
                return None
            body = " ".join(f"{m.type} {m.name};" for m in nested.members)
            spelling = f"{nested.kind} {{ {body} }}{inner[1]}"
        members.append(
            EmbeddedAggregateMember(
                text.decode("utf-8", "replace") if isinstance(text, bytes) else text,
                spelling,
                _attribute(child, "DW_AT_bit_size") or None,
            )
        )
    kind = "union" if record.tag == "DW_TAG_union_type" else "struct"
    return EmbeddedAggregate(kind, tuple(members)) if members else None


def embedded_aggregates(
    children: Any, cu: Any, spell: Any
) -> dict[str, EmbeddedAggregate] | None:
    """The unnamed records that named fields of a record are declared with.

    Their own DIEs have no name, so nothing else in the snapshot holds their
    members. *spell* gives a member DIE's type spelling.
    """
    found: dict[str, EmbeddedAggregate] = {}
    for child in children:
        name = child.attributes.get("DW_AT_name")
        if child.tag != "DW_TAG_member" or name is None:
            continue
        inner = _unnamed_record(child, cu)
        shape = None if inner is None else _shape(inner[0], cu, spell, 1)
        if shape is not None:
            text = name.value
            key = text.decode("utf-8", "replace") if isinstance(text, bytes) else text
            found[key] = shape
    return found or None


def embedded_aggregate(die: Any, cu: Any, spell: Any) -> EmbeddedAggregate | None:
    """The unnamed record a variable is declared with, or ``None``."""
    inner = _unnamed_record(die, cu)
    return None if inner is None else _shape(inner[0], cu, spell, 1)
