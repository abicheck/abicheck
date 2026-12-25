# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""A virtual function appended to a class nobody can derive from.

A longer vtable breaks an old client in two ways: a client class derived from
this one has a table without the new slot, or the client emitted the class's own
table and that shorter copy is the one the library ends up using. Neither can
happen when the old class was already ``final``, the library owns the table
because a key function is defined there (Itanium C++ ABI 5.2.3), and no code
inlined into the client refers to the table to build or destroy an object: GCC
links such a program with a copy relocation, and the library then reads the
shorter copy too. The slots an old client does use stay where they were.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..diff_cxx_rules import owner_class_of
from ..model import AbiSnapshot, Function, RecordType, resolved_fact_value
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.owner_recovery import itanium_class_metadata_owner
from ..model.synthetic_key import synthetic_ctor_owner
from .record_lookup import RecordLookup, records_by_qualified_name

__all__ = ["grade_final_class_appends"]

_KINDS = frozenset(
    {ChangeKind.TYPE_VTABLE_CHANGED, ChangeKind.VTABLE_SLOT_COUNT_CHANGED}
)

_REASON = (
    "The class was already final, so no client overrides it, and every slot an "
    "existing binary calls is unchanged. A program that copies the object can hold "
    "its own copy of the table, without the added slot."
)


def _is_copy_or_move(ctor: Function, leaf: str) -> bool:
    if len(ctor.params) != 1 or "&" not in ctor.params[0].type:
        return False
    words = ctor.params[0].type.replace("&", " ").replace("const", " ").split()
    return len(words) == 1 and words[0].rsplit("::", 1)[-1] == leaf


def _library_owns_table(record: RecordType, snapshot: AbiSnapshot) -> bool:
    """Whether a client compiled against *record* never names its vtable."""
    leaf = record.name.rsplit("::", 1)[-1]
    owner = record.qualified_name or record.name
    key_function = constructor = False
    for f in snapshot.declarations.functions:
        name = f.name.rsplit("::", 1)[-1]
        if name.lstrip("~") != leaf and (name.startswith("~") or not f.is_virtual):
            continue
        # CastXML gives a constructor a key of its own and a destructor none
        # that names its class: an unplaced one may be this class's.
        placed = synthetic_ctor_owner(f.mangled) or owner_class_of(f)
        if placed not in (owner, None):
            continue
        if f.is_virtual:
            key_function |= (
                placed == owner and not f.is_inline and not f.is_pure_virtual
            )
            if f.is_inline and name.startswith("~"):
                return False
        elif name == leaf and not _is_copy_or_move(f, leaf):
            if f.is_inline and not f.is_deleted:
                return False
            constructor |= placed == owner
    return key_function and constructor


def _bases(record: RecordType) -> list[str] | None:
    """The direct base names; ``None`` when unknown or when one is virtual."""
    names, virtual = record.bases_fact, record.virtual_bases_fact
    if names is None or not names.is_present or virtual is None:
        return None
    return names.value if virtual.is_present and not virtual.value else None


def _appended(before: RecordType, after: RecordType, old: AbiSnapshot) -> bool:
    slots = resolved_fact_value(before.vtable_fact, [])
    grown = resolved_fact_value(after.vtable_fact, [])
    final = before.is_final_fact
    return (
        final is not None
        and final.is_present
        and final.value is True
        and 0 < len(slots) < len(grown)
        and grown[: len(slots)] == slots
        and _bases(before) is not None
        and _bases(before) == _bases(after)
        and _library_owns_table(before, old)
    )


def grade_final_class_appends(
    changes: Iterable[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes*, with a vtable growth no old client can see graded as a risk."""
    out = list(changes)
    grown = [c for c in out if c.kind in _KINDS and c.effective_verdict is None]
    if not grown or old.pe is not None or new.pe is not None:
        return out
    lookups = [RecordLookup(s.declarations.types) for s in (old, new)]
    records = [records_by_qualified_name(s) for s in (old, new)]
    for change in grown:
        owner = itanium_class_metadata_owner(change.symbol)
        if owner:
            before, after = (side.get(owner) for side in records)
        else:
            before, after = (
                side.resolve(change.symbol, change.entity_id) for side in lookups
            )
        if before is None or after is None or not _appended(before, after, old):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_reason = _REASON
        change.modulation_rule = "final-class-vtable-append"
        change.description += " " + _REASON
    return out
