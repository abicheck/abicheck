# SPDX-License-Identifier: Apache-2.0
"""D2. Exhaust one finite domain of matched-field inputs to the raw offset rule.

Use L1 path offsets as scalar stress values. No nested record is given to
the checker here. The subject is always an ordinary one-byte field with
check_type enabled. Visibility, acquisition, matching and policy are outside
this experiment. No implementation equivalence for arbitrary inputs follows.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import product
from typing import Any

from abiforge.checkers.detector_transfer import OffsetRow, offset_rows
from abiforge.run import recursive_layout


@dataclass(frozen=True)
class OffsetKey:
    field: str
    namespace: str | None
    old_bits: int | None
    new_bits: int | None


def _expected(key: OffsetKey) -> tuple[str, tuple[OffsetRow, ...]]:
    """One-cell model of AbiLean.FieldOffset's frozen read, with padding elsewhere."""
    if key.old_bits is None or key.new_bits is None:
        return "unknown", ()
    provider = {key.new_bits: key.field}
    if provider.get(key.old_bits) == key.field:
        return "unchanged", ()
    return "moved", (
        OffsetRow(
            "Row",
            f"{key.namespace}::Row" if key.namespace else None,
            key.field,
            str(key.old_bits),
            str(key.new_bits),
            True,
        ),
    )


def audit() -> dict[str, Any]:
    """Check the raw projection and challenge its key with D1's multi-edit mask."""
    layouts = recursive_layout.cases(recursive_layout.FIXTURE.read_bytes())
    # Include a collision with zero if a caller truncates to 16 bits.
    offsets = [*sorted({0, 8, 65536, *(8 * row[5] for row in layouts)}), None]
    subjects = (("tag", None), ("sibling", None), ("tag", "api"))
    counts: Counter[str] = Counter()
    mismatches = []
    raw_conflicts = mask_conflicts = refined_conflicts = 0
    counterexample = None
    keys = 0
    for (field, ns), old, new in product(subjects, offsets, offsets):
        key = OffsetKey(field, ns, old, new)
        keys += 1
        status, expected = _expected(key)
        projections = set()
        # For each value of the extra bit, collect all observed fault outcomes.
        outcomes: dict[bool, set[bool]] = {False: set(), True: set()}
        for before, after in product((False, True), repeat=2):
            counts[status] += 1
            rows = offset_rows(field, ns, old, new, before, after)
            projections.add(rows)
            if rows != expected:
                mismatches.append(
                    {
                        "key": asdict(key),
                        "signed": [before, after],
                        "expected": [asdict(row) for row in expected],
                        "actual": [asdict(row) for row in rows],
                    }
                )
                continue
            # Restrict D1's mutation to this one row. Test fault retention
            # only where the baseline has known evidence and matched the model.
            if status != "unknown":
                changed = before != after
                corrupted = () if changed else rows
                outcomes[changed].add(corrupted != expected)
        raw_conflicts += len(projections) > 1
        refined_conflicts += sum(len(hits) > 1 for hits in outcomes.values())
        if len(outcomes[False] | outcomes[True]) > 1:
            mask_conflicts += 1
            if counterexample is None:
                counterexample = {
                    "key": asdict(key),
                    "unchanged_signedness_hits": sorted(outcomes[False]),
                    "changed_signedness_hits": sorted(outcomes[True]),
                }

    return {
        "predicate": "abicheck.diff_types._diff_type_field_pair",
        "projection": "TYPE_FIELD_OFFSET_CHANGED",
        "offsets_bits": offsets,
        "cases": counts.total(),
        "evidence": dict(counts),
        "keys": keys,
        "mismatches": mismatches,
        "raw_conflicting_keys": raw_conflicts,
        "multi_edit_mask": {
            "conflicting_keys": mask_conflicts,
            "conflicts_after_adding_signedness_change": refined_conflicts,
            "counterexample": counterexample,
        },
        "passed": not mismatches
        and not raw_conflicts
        and mask_conflicts > 0
        and not refined_conflicts,
        "checker_transfer": "unproved",
        "retain_full_matrix": True,
    }


def main() -> int:
    result = audit()
    print(json.dumps(result, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
