# SPDX-License-Identifier: Apache-2.0
"""Check Lean's three-case L2 witness against the current evaluator before building."""

from __future__ import annotations

import csv
from itertools import combinations
from pathlib import Path
from typing import TypedDict

from abiforge.model.calibration import Pair
from abiforge.model.config import HEADERS_STRIPPED, EvidenceSet
from abiforge.run.calibration_score import score, seeded_answers

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/calibration_selection.csv"
)
L2_FAULTS = frozenset(
    {
        "always_breaking",
        "always_compatible",
        "always_unknown",
        "all_records_public",
        "ignore_pointer_records",
        "wrong_entity",
    }
)


def polarity(pair: Pair) -> str:
    required = {claim.required for claim in pair.claims}
    if len(required) == 2:
        return "mixed"
    return "break" if True in required else "control"


def rejected_answers(pair: Pair, evidence: EvidenceSet) -> set[str]:
    """Exercise synthetic answers only. No host probes or checker output here."""
    answers = seeded_answers(pair.claims, evidence)
    rejected = {
        fault
        for fault, answer in answers.items()
        if not score(pair.claims, evidence, answer, "synthetic control").accepted
    }
    if "reference" in rejected:
        raise ValueError("compliant synthetic answer was rejected")
    return rejected


class Selection(TypedDict):
    scope: str
    domain_size: int
    selected: list[str]
    minimum: int
    smaller_subsets_checked: int
    faults: list[str]
    omitted_cases: list[str]
    family_polarity_lower_bound: int


def selection(cases: dict[str, Pair], export: Path = EXPORT) -> Selection:
    """Require exact agreement on selected rows and exhaust all smaller candidates."""
    with export.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != ["case", "polarity", "fault"]:
            raise ValueError("unexpected Lean calibration export header")
        rows = [(case, label, fault) for case, label, fault in reader]
    selected = list(dict.fromkeys(case for case, _, _ in rows))
    if len(selected) != 3 or not cases.keys() >= set(selected):
        raise ValueError("expected three distinct registered L2 cases")

    hits = {
        name: rejected_answers(pair, HEADERS_STRIPPED) for name, pair in cases.items()
    }
    if set().union(*hits.values()) != L2_FAULTS:
        raise ValueError("the L2 evaluator fault inventory changed")
    labels = {name: polarity(pair) for name, pair in cases.items()}
    expected = [(name, labels[name], f) for name in selected for f in hits[name]]
    if sorted(rows) != sorted(expected):
        raise ValueError(
            "Lean export differs from the measured L2 polarities or fault hits"
        )

    def covers(names: tuple[str, ...]) -> bool:
        return {labels[n] for n in names} == {
            "break",
            "control",
            "mixed",
        } and set().union(*(hits[n] for n in names)) == L2_FAULTS

    if not covers(tuple(selected)):
        raise ValueError("incomplete L2 calibration witness")
    checked = 0
    for size in range(len(selected)):
        for candidate in combinations(cases, size):
            if covers(candidate):
                raise ValueError(f"smaller L2 witness: {candidate}")
            checked += 1
    return {
        "scope": "L2 evaluator polarities and synthetic faults",
        "domain_size": len(cases),
        "family_polarity_lower_bound": len(
            {(n.partition("/")[0], labels[n]) for n in cases}
        ),
        "selected": selected,
        "minimum": len(selected),
        "smaller_subsets_checked": checked,
        "faults": sorted(L2_FAULTS),
        "omitted_cases": sorted(cases.keys() - set(selected)),
    }
