# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""What a base-class list change did to the compiled object.

``compare/base_class_diff`` reports that the list differs, and the ``_ZTI``
size detector that the runtime type description does. Neither says whether an
existing binary can tell. This module reads the subobjects the compiler laid
out on both sides -- every direct and inherited base with its offset and
access, and every data member and vtable pointer with its own -- and grades the
finding by what an old client relies on:

* every member and vtable pointer is where it was, and every base a client may
  convert to is still a base at the same offset: the change is compatible. A
  base that was gained is a risk, because a client class that also contains the
  gained type is laid out differently once it is rebuilt;
* the same, but an accessible base is gone, or a public member is now behind a
  base that is not public: source that uses it stops compiling, while compiled
  code already carries the (unchanged) offset, so this is a source break. A
  class with run-time type information keeps the breaking verdict, since
  ``catch`` and ``dynamic_cast`` look the base up by name;
* the same, but the class was an aggregate and its bases, which come first in
  its initializer list, are not the same ones in the same order, or a member
  left the list for a base: ``S{1, 2}`` or ``S{.a = 1}`` stops compiling, which
  is a source break;
* anything else, or anything not known on both sides, keeps the kind's own
  breaking verdict.

The rules are those of the Itanium C++ ABI. The Microsoft ABI returns a class
with any base through memory, so PE needs positive evidence of MinGW on both sides.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from ..model import AbiSnapshot, AccessLevel, RecordType, resolved_fact_value
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.owner_recovery import itanium_class_metadata_owner
from ..model.qualified_name_split import split_top_level_scopes
from ..model.source_name_table import AGGREGATE, TEMPLATE_SPECIALIZATION, family_rows
from .mingw_abi import itanium_pair, narrowed_rtti
from .record_lookup import RecordLookup, records_by_qualified_name
from .template_surface import strip_template_args
from .unnamed_layout import member_content

__all__ = ["grade_base_changes"]

_GRADED = frozenset(
    {
        ChangeKind.TYPE_BASE_CHANGED,
        ChangeKind.BASE_CLASS_POSITION_CHANGED,
        ChangeKind.RTTI_INHERITANCE_CHANGED,
        # A member hoisted into a base, or taken over from one, is still where
        # it was; one that is really gone or new changes the member set.
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_ADDED,
    }
)

_REASONS = {
    Verdict.COMPATIBLE: (
        "Every member and every base a client can use keeps its offset, so "
        "existing binaries are unaffected."
    ),
    Verdict.COMPATIBLE_WITH_RISK: (
        "Every member and every existing base keeps its offset, so existing "
        "binaries are unaffected. A client class that also contains the added "
        "base type can change layout when it is rebuilt."
    ),
    Verdict.API_BREAK: (
        "Every member keeps its offset, so existing binaries are unaffected, "
        "but source that converts to the removed base, or names a member the new "
        "base hides, no longer compiles."
    ),
}

#: From the mildest grade to the strongest.
_ORDER = (Verdict.COMPATIBLE, Verdict.COMPATIBLE_WITH_RISK, Verdict.API_BREAK)

#: The headers say whether the class was an aggregate; debug info does not.
_AGGREGATE_UNKNOWN = (
    " Whether brace initialization of the class still compiles is not recorded."
)
_AGGREGATE_REASON = (
    "Every member keeps its offset, so existing binaries are unaffected, but "
    "the class was an aggregate and its list of bases and members changed, so "
    "source that initializes the members with braces or designators ({}) no "
    "longer compiles."
)


@dataclass
class _Layout:
    """The subobjects of one class: what an old client's offsets refer to."""

    #: (offset, name, content) of each member; ``<vptr>`` for a vtable pointer.
    members: set[tuple[int, str, str]] = field(default_factory=set)
    #: Members any client may name; a base's access caps its members'.
    public: set[tuple[int, str]] = field(default_factory=set)
    #: base -> (offset, whether a client may convert to it)
    subobjects: dict[str, tuple[int, bool]] = field(default_factory=dict)


def _base_record_name(
    label: str, derived: RecordType, records: Mapping[str, RecordType]
) -> str:
    """The recorded class *label* names from *derived*, or *label* itself.

    A base is spelled as the class writes it, so without the enclosing scopes.
    """
    scopes = split_top_level_scopes(derived.qualified_name or derived.name)
    for end in range(len(scopes), 0, -1):
        if (name := "::".join((*scopes[:end], label))) in records:
            return name
    return label


def _collect(
    record: RecordType,
    records: Mapping[str, RecordType],
    out: _Layout,
    at: int = 0,
    accessible: bool = True,
    public: bool = True,
    depth: int = 0,
) -> bool:
    """Add *record*, placed at bit *at*, to *out*; ``False`` when unknown."""
    bases = record.cxx_direct_bases_fact
    names, virtual = record.bases_fact, record.virtual_bases_fact
    if (
        depth > 32
        or record.is_opaque
        or record.size_bits is None
        or names is None
        or not names.is_present
        or virtual is None
        or not virtual.is_present
        or virtual.value
    ):
        return False
    vptr = record.vptr_offset_bits_fact
    vptr_known = vptr is not None and vptr.is_present and vptr.value is not None
    if vptr is not None and vptr.is_present and vptr.value is not None:
        out.members.add((at + vptr.value, "<vptr>", ""))
    for member in record.fields:
        if member.offset_bits is None:
            return False
        content = member_content(record, member)
        if content is None:
            return False  # Another type may stand where this one stood.
        out.members.add((at + member.offset_bits, member.name, content))
        if public and member.access == AccessLevel.PUBLIC:
            out.public.add((at + member.offset_bits, member.name))
    labels = names.value or []
    if not record.fields and not labels and record.size_bits > 8 and not vptr_known:
        # Bytes with no recorded owner: comparable only as a whole.
        out.members.add((at, f"<{record.qualified_name or record.name}>", ""))
    resolved = bases.value if bases.is_present else None
    if resolved is not None and len(resolved) != len(labels):
        return False
    access = record.base_access_fact.value if record.base_access_fact.is_present else {}
    for index, label in enumerate(labels):
        offset = record.base_offsets.get(
            label, record.base_offsets.get(split_top_level_scopes(label)[-1])
        )
        if offset is None:
            return False
        offset += at
        level = (access or {}).get(label, "public")
        usable = accessible and level != "private"
        name = (
            resolved[index].identity
            if resolved is not None
            else _base_record_name(label, record, records)
        )
        if name in out.subobjects and out.subobjects[name][0] != offset:
            return False  # Two subobjects of one type: the name is not a place.
        known = out.subobjects.get(name, (offset, False))[1]
        out.subobjects[name] = (offset, usable or known)
        base = records.get(name)
        if base is None:
            # A base with no recorded definition: opaque, but comparable.
            out.members.add((offset, f"<{name}>", ""))
        elif not _collect(
            base, records, out, offset, usable, public and level == "public", depth + 1
        ):
            return False
    return True


def _slots(record: RecordType) -> int | None:
    fact = record.vtable_fact
    return len(fact.value or ()) if fact is not None and fact.is_present else None


def _has_runtime_type(snap: AbiSnapshot, record: RecordType, name: str) -> bool:
    """Whether code outside the class can find its bases at run time."""
    vptr = record.vptr_offset_bits_fact
    if vptr is None or not vptr.is_present or vptr.value is not None:
        return True
    table = snap.elf.symbols if snap.elf is not None else None
    if not table and snap.macho is not None:
        table = list(snap.macho.exports)  # type: ignore[arg-type]
    if not table:
        return True
    return any(
        entry.name.startswith("_ZTI")
        and itanium_class_metadata_owner(entry.name) == name
        for entry in table
    )


def _aggregate_row(record: RecordType, table: Mapping[str, str]) -> str | None:
    """How brace initialization of *record* reads: an instance of a class
    template has the row of the pattern it was made from."""
    name = record.qualified_name or record.name
    if (row := table.get(AGGREGATE + name)) is not None or "<" not in name:
        return row
    compact = "".join(name.split())
    if any(
        "".join(written.split()) == compact
        for written in family_rows(table, TEMPLATE_SPECIALIZATION)
    ):
        return None  # A class of its own, which the pattern does not describe.
    return table.get(AGGREGATE + strip_template_args(name))


def _base_list(record: RecordType) -> list[str]:
    resolved = record.cxx_direct_bases_fact
    if resolved.is_present:
        return [base.identity for base in resolved.value or ()]
    return resolved_fact_value(record.bases_fact, [])


def _lost_initializer(
    before: RecordType, after: RecordType, old: AbiSnapshot
) -> str | None:
    """The brace initialization of the old aggregate that the new class ends.

    Bases come first in the list, in order, then the members, and an element
    with no members of its own cannot be left out of it ([dcl.init.aggr]).
    Before C++17 a class with a base is no aggregate.
    """
    row = _aggregate_row(before, old.cxx_source_names or {})
    elements = json.loads(row).get("members") if row else None
    if not elements:
        return None
    kept = {member.name for member in after.fields}
    if _base_list(before) == _base_list(after) and all(
        m.name in kept for m in before.fields
    ):
        return None
    name = strip_template_args(before.qualified_name or before.name)
    return f"{split_top_level_scopes(name)[-1]}{{{', '.join(e or '{}' for e in elements)}}}"


def _grade(
    before: RecordType,
    after: RecordType,
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_records: Mapping[str, RecordType],
    new_records: Mapping[str, RecordType],
) -> tuple[Verdict, str] | None:
    verdict = _layout_verdict(before, after, old, new, old_records, new_records)
    if verdict is None:
        return None
    if verdict is not Verdict.API_BREAK:
        if lost := _lost_initializer(before, after, old):
            return Verdict.API_BREAK, _AGGREGATE_REASON.format(lost)
        if verdict is Verdict.COMPATIBLE_WITH_RISK and old.cxx_source_names is None:
            return verdict, _REASONS[verdict] + _AGGREGATE_UNKNOWN
    return verdict, _REASONS[verdict]


def _grade_pattern(
    name: str,
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_records: Mapping[str, RecordType],
    new_records: Mapping[str, RecordType],
) -> tuple[Verdict, str] | None:
    """The grade of a class template's pattern, which has no layout: the worst
    one of the specializations both headers lay out."""
    own = family_rows(old.cxx_source_names or {}, TEMPLATE_SPECIALIZATION)
    written = {"".join(specialization.split()) for specialization in own}
    grades = [
        _grade(record, new_records[key], old, new, old_records, new_records)
        for key, record in old_records.items()
        if "<" in key
        and key in new_records
        and strip_template_args(key) == name
        and "".join(key.split()) not in written
        and not record.is_opaque
    ]
    if not grades or None in grades:
        return None
    return max(
        (grade for grade in grades if grade is not None),
        key=lambda grade: _ORDER.index(grade[0]),
    )


def _layout_verdict(
    before: RecordType,
    after: RecordType,
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_records: Mapping[str, RecordType],
    new_records: Mapping[str, RecordType],
) -> Verdict | None:
    if before.size_bits != after.size_bits or _slots(before) != _slots(after):
        return None
    was, now = _Layout(), _Layout()
    if not (_collect(before, old_records, was) and _collect(after, new_records, now)):
        return None
    # An empty class has no data: the readers give its one byte either way.
    if before.data_size_bits != after.data_size_bits and (was.members or now.members):
        return None
    if was.members != now.members:
        return None
    if any(
        now.subobjects[name][0] != offset
        for name, (offset, _) in was.subobjects.items()
        if name in now.subobjects
    ):
        return None
    if any(
        usable and not now.subobjects.get(name, (0, False))[1]
        for name, (_, usable) in was.subobjects.items()
    ):
        name = before.qualified_name or before.name
        if _has_runtime_type(old, before, name) or _has_runtime_type(new, after, name):
            return None
        return Verdict.API_BREAK
    if was.public - now.public:
        return Verdict.API_BREAK
    if now.subobjects.keys() - was.subobjects.keys():
        return Verdict.COMPATIBLE_WITH_RISK
    if was.subobjects.keys() - now.subobjects.keys() and before.data_size_bits is None:
        # A class that loses its last base may stop lending its tail padding
        # to derived classes; without the data size that cannot be excluded.
        return Verdict.COMPATIBLE_WITH_RISK
    return Verdict.COMPATIBLE


def grade_base_changes(
    changes: Iterable[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes*, each base-list finding graded by the layout it left behind."""
    out = list(changes)
    out.extend(narrowed_rtti(out, old, new))
    graded = [
        c
        for c in out
        if c.kind in _GRADED
        and c.effective_verdict is None
        # A base that itself became inaccessible is a loss the sizes confirm.
        and c.new_value != "nonpublic"
    ]
    if not graded or not itanium_pair(old, new):
        return out
    old_records, new_records = (
        records_by_qualified_name(old),
        records_by_qualified_name(new),
    )
    lookups = [RecordLookup(s.declarations.types) for s in (old, new)]
    for change in graded:
        owner = itanium_class_metadata_owner(change.symbol)
        if owner:
            before, after = old_records.get(owner), new_records.get(owner)
        else:
            before, after = (
                lookup.resolve(change.symbol, change.entity_id) for lookup in lookups
            )
        if before is None or after is None:
            continue
        if before.is_template_pattern and after.is_template_pattern:
            graded_as = _grade_pattern(
                before.qualified_name or before.name,
                old,
                new,
                old_records,
                new_records,
            )
        else:
            graded_as = _grade(before, after, old, new, old_records, new_records)
        if graded_as is None:
            continue
        change.effective_verdict, change.modulation_reason = graded_as
        change.modulation_rule = "base-change-layout"
        change.description += " " + change.modulation_reason
    return out
