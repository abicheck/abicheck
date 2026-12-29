# SPDX-License-Identifier: Apache-2.0
"""One record name, several debug definitions: which one to compare.

A C struct tag is local to its translation unit, so a library may hold two
unrelated ``struct S``. A snapshot keeps the first definition its debug info
lists and records the others beside it. The first one depends on the link
order, so comparing first with first may set a private record against the
public one, or miss a change in the second altogether.

The header's own layout settles which definition a public record is. Without
headers, a definition both sides hold did not change, which leaves the others
to be compared with each other. Several may have changed, and each one is
compared: ``settle_conflicting_records`` returns a pair of snapshots per round.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import product

from ..detectors import DetectorResult
from ..model.change import Change
from ..model.debug_type_match import DebugRecordFacts, record_layout_verdict
from ..model.dwarf_facts import StructLayout
from ..model.entities import RecordType
from ..model.fact import replace_with_fact_sync
from ..model.semantic_ir_record_layout import with_restated_record_layout
from ..model.snapshot import AbiSnapshot
from .debug_layout_view import debug_layout_view, layout_record


def _names(snap: AbiSnapshot) -> set[str]:
    declarations = getattr(snap, "declarations", None)
    layout = getattr(declarations, "debug_layout", None)
    if layout is None:
        return set()
    return {n for n, rest in layout.struct_odr_conflicts.items() if rest}


def _definitions(snap: AbiSnapshot, name: str) -> list[StructLayout]:
    """The definitions of *name* that its header does not rule out."""
    layout = debug_layout_view(snap).layout
    first = layout.structs.get(name)
    if first is None:
        return []
    found = [first, *layout.struct_odr_conflicts.get(name, ())]
    if not snap.from_headers:
        return found
    declared = [
        r for r in snap.declarations.types if name in (r.qualified_name, r.name)
    ]
    if len(declared) != 1:
        return found
    verdicts = [
        record_layout_verdict(declared[0], DebugRecordFacts.from_struct_layout(d))
        for d in found
    ]
    for accepted in (True, None):
        if any(v is accepted for v in verdicts):
            found = [d for d, v in zip(found, verdicts, strict=True) if v is accepted]
            break
    # Another record of the same size may not contradict the header's layout,
    # but it does not have the header's members.
    members = {f.name for f in declared[0].fields if f.name}
    return [d for d in found if members <= {f.name for f in d.fields}] or found


_Pair = tuple[StructLayout, StructLayout]


def _likeness(pair: _Pair) -> tuple[int, str]:
    names = [{f.name for f in side.fields} for side in pair]
    return -len(names[0] & names[1]), repr(pair)


def _pairs(old: list[StructLayout], new: list[StructLayout]) -> list[_Pair]:
    """The definitions to compare, whatever order each side lists them in.

    An old definition that is gone was edited, possibly into one that another
    unit already had. A definition only the new side has replaces nothing.
    """
    gone = [d for d in old if d not in new]
    fresh = [d for d in new if d not in old]
    out = []
    while gone:
        pair = min(product(gone, fresh or new), key=_likeness)
        out.append(pair)
        gone.remove(pair[0])
        if fresh:
            fresh.remove(pair[1])
    if out:
        return out
    same = next(d for d in old if d in new)
    return [(same, same)]


def _with(snap: AbiSnapshot, chosen: dict[str, StructLayout]) -> AbiSnapshot:
    """*snap* with its first definitions replaced by *chosen*."""
    layout = debug_layout_view(snap).layout
    changed = {n: d for n, d in chosen.items() if layout.structs[n] is not d}
    if not changed:
        return snap

    def restated(record: RecordType) -> RecordType:
        definition = changed.get(record.qualified_name or record.name)
        if definition is None:
            return record
        read = layout_record(record.name, definition)
        return replace_with_fact_sync(
            record,
            fields=read.fields,
            size_bits=read.size_bits,
            alignment_bits=read.alignment_bits,
            is_union=read.is_union,
            kind=read.kind,
            embedded_aggregates=None,
        )

    before = snap.declarations.types
    types = before if snap.from_headers else [restated(r) for r in before]
    out = replace(
        snap,
        types=types,
        semantic_ir=with_restated_record_layout(snap.semantic_ir, before, types),
        dwarf=replace(layout, structs={**layout.structs, **changed}),
    )
    out.invalidate_indexes()
    return out


def settle_conflicting_records(
    old: AbiSnapshot, new: AbiSnapshot
) -> list[tuple[AbiSnapshot, AbiSnapshot]]:
    """Both sides, each name with several definitions reduced to one per round.

    The first round is the comparison. A further one differs from it only in
    records of which more than one definition changed (:func:`further_changes`).
    """
    pairs: dict[str, list[_Pair]] = {}
    for name in sorted(_names(old) | _names(new)):
        before, after = _definitions(old, name), _definitions(new, name)
        if before and after:
            pairs[name] = _pairs(before, after)
    if not pairs:
        return [(old, new)]
    rounds = []
    for i in range(max(map(len, pairs.values()))):
        chosen = {name: found[min(i, len(found) - 1)] for name, found in pairs.items()}
        rounds.append(
            (
                _with(old, {name: pair[0] for name, pair in chosen.items()}),
                _with(new, {name: pair[1] for name, pair in chosen.items()}),
            )
        )
    return rounds


def _row(change: Change) -> tuple[object, ...]:
    return (
        change.kind,
        change.symbol,
        change.field_name,
        change.old_value,
        change.new_value,
    )


def further_changes(known: list[Change], found: list[Change]) -> list[Change]:
    """The changes of a further round that no earlier one reported."""
    seen = {_row(change) for change in known}
    return [change for change in found if _row(change) not in seen]


def merged_results(
    results: list[DetectorResult],
    answers: list[DetectorResult],
    known: list[Change],
    found: list[Change],
) -> list[DetectorResult]:
    """*results* with what each detector added in a further round.

    *found* holds the findings of that round in the order of *answers*, and
    *known* those of every earlier round.
    """
    out = []
    start = 0
    for result, answer in zip(results, answers, strict=True):
        own = found[start : start + answer.changes_count]
        start += answer.changes_count
        # A detector that had nothing to read before may have run now.
        base = result if result.enabled or not answer.enabled else answer
        out.append(
            replace(
                base,
                changes_count=result.changes_count + len(further_changes(known, own)),
                declined=tuple(dict.fromkeys(result.declined + answer.declined)),
                declined_categories=result.declined_categories
                | answer.declined_categories,
            )
        )
    return out


def conflicting_record_warnings(old: AbiSnapshot | None, new: AbiSnapshot) -> list[str]:
    """Say which names stand for several records when no header settles it."""
    names: set[str] = set()
    for snap in (old, new):
        if snap is None or snap.from_headers:
            continue
        known = {r.qualified_name or r.name for r in snap.declarations.types}
        names |= _names(snap) & known
    if not names:
        return []
    shown = ", ".join(sorted(names)[:5]) + (", ..." if len(names) > 5 else "")
    return [
        f"{len(names)} record name(s) have several different definitions in the "
        f"debug info ({shown}); a finding on such a name may concern any of them. "
        "Provide public headers to tell them apart"
    ]
