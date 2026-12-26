# SPDX-License-Identifier: Apache-2.0
"""A type one side defines and the other's debug info says nothing about was
neither added nor removed: that side only declares it, or describes it in a unit
built or shipped without type information.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Any

from ..model import AbiSnapshot, EnumType, RecordType
from ..model.debug_vocabulary import DEFINITIONS, vocabulary_gaps
from ..model.undefined_records import undefined_records
from .union_members import union_members_known

__all__ = [
    "with_undecided_alignments",
    "with_undescribed_unions",
    "without_one_sided_definitions",
]

_SHOWN = 5
_WORD = 64


def without_one_sided_definitions(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> tuple[AbiSnapshot | None, AbiSnapshot]:
    """*old* and *new* without the records the other side leaves undefined.

    The side that lacks the definition states the limitation, so the run is
    never read as a complete comparison of those records.
    """
    if old is None:
        return old, new
    in_old, in_new = _defined(old), _defined(new)
    only_old = _unknown_to(new, in_old - in_new)
    only_new = _unknown_to(old, in_new - in_old)
    if not only_old and not only_new:
        return old, new
    return _view(old, only_old, only_new), _view(new, only_new, only_old)


def _defined(snap: AbiSnapshot) -> set[str]:
    if snap.from_headers:
        return set()
    store = snap.declarations
    entries: list[RecordType | EnumType] = [*store.types, *store.enums]
    named = {_name(entry) for entry in entries}
    return named | store.typedefs.keys()


def _unknown_to(snap: AbiSnapshot, names: set[str]) -> set[str]:
    """Which of *names*, absent from *snap*, it has no statement about."""
    if snap.from_headers:
        return set()
    if DEFINITIONS in vocabulary_gaps(snap):
        return names
    return names & undefined_records(snap)


def _name(entry: RecordType | EnumType) -> str:
    return entry.qualified_name or entry.name


def _view(snap: AbiSnapshot, dropped: set[str], lacking: set[str]) -> AbiSnapshot:
    result = copy.copy(snap)
    if dropped:
        store = snap.declarations
        layout: Any = store.debug_layout
        if layout is not None:
            layout = dataclasses.replace(
                layout,
                structs={k: v for k, v in layout.structs.items() if k not in dropped},
                enums={k: v for k, v in layout.enums.items() if k not in dropped},
            )
        ir = snap.semantic_ir
        assert ir is not None  # its store is what was just read
        unsaid = {
            store.typedef_entity_ids.get(name)
            for name in dropped & store.typedefs.keys()
        }
        ir = dataclasses.replace(
            ir,
            occurrences={
                k: v for k, v in ir.occurrences.items() if k.entity_id not in unsaid
            },
        )
        kept = dataclasses.replace(
            store,
            types=[t for t in store.types if _name(t) not in dropped],
            enums=[e for e in store.enums if _name(e) not in dropped],
            typedefs={k: v for k, v in store.typedefs.items() if k not in dropped},
            typedef_entity_ids={
                k: v for k, v in store.typedef_entity_ids.items() if k not in dropped
            },
            debug_layout=layout,
        )
        object.__setattr__(result, "semantic_ir", ir.attached(kept))
        result.invalidate_indexes()
    if lacking:
        result.dump_provenance = _stating(
            snap,
            f"debug info does not define {_listed(sorted(lacking))}, defined "
            "on the other side; they were not compared",
        )
    return result


def _stating(snap: AbiSnapshot, limitation: str) -> dict[str, Any]:
    stated: dict[str, Any] = dict(snap.dump_provenance or {})
    stated["extraction_limitations"] = [
        *stated.get("extraction_limitations", []),
        limitation,
    ]
    return stated


def with_undecided_alignments(old: AbiSnapshot, new: AbiSnapshot) -> AbiSnapshot:
    """*new*, stating which records *old* aligns by hand while *new*'s debug info
    leaves its own alignment open."""
    if old.from_headers or new.from_headers:
        return new
    silent = {_name(t): t for t in new.declarations.types if t.alignment_bits is None}
    undecided = sorted(
        name
        for name, record in ((_name(t), t) for t in old.declarations.types)
        if name in silent
        and record.size_bits == silent[name].size_bits
        and (record.alignment_bits or 0) > _natural_bits(record)
    )
    if not undecided:
        return new
    return _with_limitation(
        new,
        f"debug info leaves the alignment of {_listed(undecided)} open; it was not "
        "compared",
    )


def with_undescribed_unions(old: AbiSnapshot, new: AbiSnapshot) -> AbiSnapshot:
    """*new*, stating which unions of both sides its debug info gives a size and
    no members, as GCC does for a transparent union: another member, or one that
    is gone, does not show."""
    if new.from_headers:
        return new
    known = {_name(t) for t in old.declarations.types}
    silent = sorted(
        _name(t)
        for t in new.declarations.types
        if t.is_union and not union_members_known(t) and _name(t) in known
    )
    if not silent:
        return new
    return _with_limitation(
        new,
        f"debug info does not list the members of {_listed(silent)}; they were "
        "not compared",
    )


def _listed(names: list[str]) -> str:
    more = f" and {len(names) - _SHOWN} more" if len(names) > _SHOWN else ""
    return ", ".join(names[:_SHOWN]) + more


def _with_limitation(snap: AbiSnapshot, limitation: str) -> AbiSnapshot:
    result = copy.copy(snap)
    result.dump_provenance = _stating(snap, limitation)
    return result


def _natural_bits(record: RecordType) -> int:
    """The widest alignment *record*'s members ask for, as far as it is known."""
    known = [f.type_abi_fact for f in record.fields]
    return max(
        (
            _WORD if fact is None or fact.value is None else fact.value.align * 8
            for fact in known
        ),
        default=_WORD,
    )
