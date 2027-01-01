# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""A virtual function appended to a class nobody can derive from.

A longer vtable breaks an old client in two ways: a client class derived from
this one has a table without the new slot, or the client emitted the class's own
table and that shorter copy is the one the library ends up using. Neither can
happen when the old class was already ``final``, the library owns the table
because a key function is defined there (Itanium C++ ABI 5.2.3), and no code
inlined into the client refers to the table: GCC links such a program with a
copy relocation, and the library then reads the shorter copy too. Every
constructor (copy and move included) and every destructor that is not trivial
writes the table's address into the object, so each one the client can use must
be the library's. The slots an old client does use stay where they were.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from ..diff_cxx_rules import owner_class_of
from ..model import AbiSnapshot, Function, RecordType, resolved_fact_value
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.owner_recovery import itanium_class_metadata_owner
from ..model.pointer_declarator import is_pointer_spelling
from ..model.qualified_name_split import split_top_level_scopes
from ..model.source_name_table import SPECIAL_MEMBERS
from ..model.synthetic_key import synthetic_ctor_owner
from .mingw_abi import itanium_pair
from .record_lookup import RecordLookup, records_by_qualified_name

__all__ = ["grade_final_class_appends"]

_KINDS = frozenset(
    {ChangeKind.TYPE_VTABLE_CHANGED, ChangeKind.VTABLE_SLOT_COUNT_CHANGED}
)

_REASON = (
    "The class was already final, so no client overrides it, every slot an "
    "existing binary calls is unchanged, and only the library's own constructors "
    "and destructor refer to the table."
)

#: What a spelled type can carry before its name.
_KEYWORDS = frozenset({"const", "volatile", "enum", "struct", "class", "union"})


def _is_copy_or_move(ctor: Function, leaf: str) -> bool:
    if len(ctor.params) != 1 or "&" not in ctor.params[0].type:
        return False
    words = ctor.params[0].type.replace("&", " ").replace("const", " ").split()
    return len(words) == 1 and words[0].rsplit("::", 1)[-1] == leaf


def _offered(record: RecordType, snapshot: AbiSnapshot) -> dict[str, str] | None:
    """How the class offers each special operation; ``None`` when not recorded."""
    name = record.qualified_name or record.name
    row = (snapshot.cxx_source_names or {}).get(SPECIAL_MEMBERS + name)
    return json.loads(row) if row is not None else None


def _client_transfers(
    record: RecordType, snapshot: AbiSnapshot, written: list[Function]
) -> bool:
    """Whether a client can copy or move the object with code of its own."""
    if any(f.is_inline and not f.is_deleted for f in written):
        return True
    offered = _offered(record, snapshot)
    if offered is None:
        # One that is written, even as deleted, leaves no implicit one.
        return not written
    return any(offered.get(op, "declared") != "declared" for op in ("copy", "move"))


def _trivially_destroyed(record: RecordType, snapshot: AbiSnapshot) -> bool:
    """Whether destroying the bases and members of *record* runs no code."""
    records = records_by_qualified_name(snapshot)
    declarations = snapshot.declarations
    enums = {enum.qualified_name or enum.name for enum in declarations.enums}
    owner = split_top_level_scopes(record.qualified_name or record.name)
    scopes = ["::".join((*owner[:end], "")) for end in range(len(owner), -1, -1)]

    def trivial(spelled: str, depth: int = 0) -> bool:
        spelled = spelled.partition("[")[0].strip()
        if (
            is_pointer_spelling(spelled)
            or spelled[-1:] == "&"
            or is_fundamental_type_spelling(spelled)
        ):
            return True
        words = (w for w in spelled.split() if w not in _KEYWORDS)
        leaf = " ".join(words)
        # A field's type is spelled as the class writes it.
        for name in (scope + leaf for scope in scopes):
            if name in enums:
                return True
            if (part := records.get(name)) is not None:
                return part.is_trivially_copyable is True
            if (target := declarations.typedefs_qualified.get(name)) is not None:
                return depth < 16 and trivial(target, depth + 1)
        return False

    return _bases(record) == [] and all(trivial(m.type) for m in record.fields)


def _client_destroys(
    record: RecordType, snapshot: AbiSnapshot, written: list[Function]
) -> bool:
    """Whether the destructor a client compiles itself refers to the table.

    A trivial one does nothing. Any other one first stores the address."""
    used = [f for f in written if not f.is_deleted]
    if used and not any(f.is_inline for f in used):
        return False
    how = (_offered(record, snapshot) or {}).get("destroy")
    if used and how != "defaulted":
        return True
    if any(f.is_virtual for f in used):
        return True
    return not _trivially_destroyed(record, snapshot)


def _library_owns_table(record: RecordType, snapshot: AbiSnapshot) -> bool:
    """Whether a client compiled against *record* never names its vtable."""
    leaf = record.name.rsplit("::", 1)[-1]
    owner = record.qualified_name or record.name
    key_function = constructor = False
    transfers: list[Function] = []
    destructors: list[Function] = []
    for f in snapshot.declarations.functions:
        name = f.name.rsplit("::", 1)[-1]
        if name.lstrip("~") != leaf and (name.startswith("~") or not f.is_virtual):
            continue
        # CastXML gives a constructor a key of its own and a destructor none
        # that names its class: an unplaced one may be this class's.
        placed = synthetic_ctor_owner(f.mangled) or owner_class_of(f)
        if placed not in (owner, None):
            continue
        # CastXML lists the implicit members too; clang does not.
        written = f.is_compiler_generated is not True
        if name == f"~{leaf}" and written:
            destructors.append(f)
        if f.is_virtual:
            key_function |= (
                placed == owner and not f.is_inline and not f.is_pure_virtual
            )
        elif name == leaf and _is_copy_or_move(f, leaf):
            transfers += [f] if written else []
        elif name == leaf:
            if f.is_inline and not f.is_deleted:
                return False
            constructor |= placed == owner
    return (
        key_function
        and constructor
        and not _client_destroys(record, snapshot, destructors)
        and not _client_transfers(record, snapshot, transfers)
    )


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
    if not grown or not itanium_pair(old, new):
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
