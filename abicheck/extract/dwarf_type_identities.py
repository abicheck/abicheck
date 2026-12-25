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
    RecordType,
)
from ..model.specialization_spelling import split_top_level
from .dwarf_access import access_from_dwarf, default_member_access_for_tag
from .dwarf_member_slots import MemberSlots
from .dwarf_refs import resolve_die_ref
from .dwarf_slot_types import SlotTypes

__all__ = [
    "TypeIdentities",
    "default_member_access",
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

    def __init__(self, members: MemberSlots | None = None) -> None:
        #: What the records' members and the aliases' files say beyond a type.
        self.members = members or MemberSlots()
        self._names: dict[int, str] = {}
        self._targets: dict[int, int | None] = {}
        self._slots: list[tuple[Any, str, int]] = []
        #: The full type of the same slots.
        self.types = SlotTypes()
        self._bases: list[tuple[RecordType, list[tuple[int, bool, AccessLevel]]]] = []

    def name(self, die: Any, qualified: str) -> None:
        """Record that *die* declares or defines *qualified* (first name wins:
        an unnamed type answers to the first alias that names it)."""
        self._names.setdefault(die.offset, qualified)

    def slot(self, owner: Any, fact: str, die: Any, cu: Any) -> None:
        """Fill *owner*'s *fact* with what *die*'s ``DW_AT_type`` names."""
        self.types.note(owner, fact, die, cu)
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

    def typedef(self, qualified: str, die: Any, cu: Any) -> None:
        self.types.typedef(qualified, die, cu)
        self.members.typedef(qualified, die, cu)

    def of_record(self, record: RecordType, die: Any, children: Any, cu: Any) -> None:
        """Note *record*'s members and its direct bases."""
        children = list(die.iter_children()) if children is None else children
        self.members.record(record.name, die, children, cu, self.types.text)
        self._of_bases(record, die, children, cu)

    def _of_bases(self, record: RecordType, die: Any, children: Any, cu: Any) -> None:
        """Note the direct bases, with the access each one states."""
        found: list[tuple[int, bool, AccessLevel]] = []
        for child in children:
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

    def slot_types(self, walk: Any) -> dict[str, str]:
        """``AbiSnapshot.resolved_slot_types`` of the finished *walk*."""
        return self.types.table(
            self._names,
            walk.functions,
            walk.variables,
            walk.types,
            self.members.rows(),
        )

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
