# SPDX-License-Identifier: Apache-2.0
"""Cross-check the Lean observation classes against frozen Linux clients.

Only the public prototype, export and selected client outcomes are available
to the classifier. Neither the variant name nor the binary hash is evidence
of a protocol change. A missing export means the verified rename in this
finite domain, never an arbitrary execution failure.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.run.c_hidden_clients import PARAMETERS

_TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/hidden_contracts.csv"
_FAMILIES = PARAMETERS
_VARIANTS = ("control", "hidden", "hidden0", "hidden_both", "visible")
_SELECTORS = (0, 1)
_SCHEDULES = {"none": (), "0": (0,), "1": (1,), "both": _SELECTORS}
_SCHEDULE_TABLE = _TABLE.with_name("hidden_schedules.csv")
_Key = tuple[str, str, int]
_Observation = tuple[bool, bool, bool]
_ScheduleKey = tuple[str, str, str]


def _table(path: Path) -> dict[_Key, _Observation]:
    expected = {}
    with path.open(newline="", encoding="utf-8") as stream:
        records = csv.reader(stream)
        if next(records, []) != [
            "family",
            "variant",
            "selector",
            "public_changed",
            "client_changed",
            "incompatible",
        ]:
            raise ValueError("unexpected hidden-contract Lean header")
        for family, variant, selector, public, client, incompatible in records:
            key = (family, variant, int(selector))
            if key in expected or {public, client, incompatible} - {"true", "false"}:
                raise ValueError(f"invalid Lean row: {key}")
            expected[key] = (public == "true", client == "true", incompatible == "true")
    if set(expected) != set(product(_FAMILIES, _VARIANTS, _SELECTORS)):
        raise ValueError("incomplete or unexpected Lean domain")
    return expected


def _public(family: str, symbol: str) -> dict[str, list[str]]:
    return {
        "exports": [symbol],
        "declarations": [f"int {symbol}(unsigned key, {_FAMILIES[family]});"],
    }


def _measure(
    rows: list[dict[str, Any]], expected: dict[_Key, _Observation]
) -> dict[_Key, tuple[bool, bool]]:
    measured: dict[_Key, tuple[bool, bool]] = {}
    hashes: dict[str, str] = {}
    for row in rows:
        family, variant, selector = key = (
            row["family"],
            row["variant"],
            row["selector"],
        )
        if type(selector) is not int or key not in expected or key in measured:
            raise ValueError(f"unexpected or duplicate client observation: {key}")
        digest = row["client_sha256"]
        if not digest or hashes.setdefault(family, digest) != digest:
            raise ValueError(f"not the frozen client: {key}")
        public = row["old_public"] != row["new_public"]
        symbol = "replacement" if public else "entry"
        if row["old_public"] != _public(family, "entry") or row[
            "new_public"
        ] != _public(family, symbol):
            raise ValueError(f"unmodelled declaration or export: {key}")
        outcome = row["outcome"], row["after"]
        allowed = (
            {("missing_symbol", 127)}
            if public
            else {("returned", 17), ("returned", 29)}
        )
        if row["before"] != 17 or outcome not in allowed:
            raise ValueError(f"unmodelled client outcome: {key}")
        if (row["verdict"], row["exit_code"]) != (
            ("BREAKING", 4) if public else ("NO_CHANGE", 0)
        ):
            raise ValueError(f"unexpected L2 classification: {key}")
        measured[key] = (public, outcome != ("returned", row["before"]))
    if measured.keys() != expected.keys():
        raise ValueError("missing client observations")
    return measured


def _assessments(path: Path) -> dict[_ScheduleKey, str]:
    expected = {}
    with path.open(newline="", encoding="utf-8") as stream:
        records = csv.reader(stream)
        if next(records, []) != ["family", "variant", "schedule", "assessment"]:
            raise ValueError("unexpected Lean assessment header")
        for family, variant, schedule, assessment in records:
            key = family, variant, schedule
            if key in expected:
                raise ValueError(f"duplicate Lean assessment: {key}")
            expected[key] = assessment
    if set(expected) != set(product(_FAMILIES, _VARIANTS, _SCHEDULES)):
        raise ValueError("incomplete or unexpected Lean schedules")
    return expected


def _schedules(
    family: str,
    worlds: dict[str, _Observation],
    expected: dict[_ScheduleKey, str],
) -> list[dict[str, Any]]:
    """Classify by grouping identical views and inspecting their native labels."""
    schedules = []
    for name, probes in _SCHEDULES.items():
        labels: dict[tuple[bool, ...], set[bool]] = defaultdict(set)
        views = {}
        for variant, (public, first, second) in worlds.items():
            # With fixed data 17/29 and a verified rename, change bits and
            # the public bit uniquely identify these raw observed outcomes.
            view = (public, *((first, second)[i] for i in probes))
            labels[view].add(first or second)
            views[variant] = view
        assessments = {}
        for variant, observed in views.items():
            decision = {
                frozenset({False}): "compatible",
                frozenset({True}): "incompatible",
            }.get(frozenset(labels[observed]), "unknown")
            if decision != expected[family, variant, name]:
                raise ValueError(
                    f"partial assessment disagrees with Lean: {family}/{variant}/{name}"
                )
            assessments[variant] = decision
        schedules.append({"selectors": list(probes), "assessments": assessments})
    return schedules


def verify_observations(
    rows: list[dict[str, Any]],
    table: Path = _TABLE,
    schedule_table: Path = _SCHEDULE_TABLE,
) -> dict[str, Any]:
    """Require a complete native replay and the same minimal schedule per family."""
    assessments = _assessments(schedule_table)
    expected = _table(table)
    measured = _measure(rows, expected)
    result = {}
    for family in _FAMILIES:
        worlds = {}
        for variant in _VARIANTS:
            left, right = (measured[family, variant, i] for i in _SELECTORS)
            for i, (public, changed) in enumerate((left, right)):
                if (
                    left[0] != right[0]
                    or (public, changed, left[1] or right[1])
                    != expected[family, variant, i]
                ):
                    raise ValueError(
                        f"native and Lean disagree: {family}/{variant}/{i}"
                    )
            worlds[variant] = left[0], left[1], right[1]
        schedules = _schedules(family, worlds, assessments)
        exact = [
            s["selectors"]
            for s in schedules
            if "unknown" not in s["assessments"].values()
        ]
        if exact != [[0, 1]]:
            raise ValueError(f"unexpected exact schedules: {family}, {exact}")
        result[family] = {"minimum_selectors": exact[0], "schedules": schedules}
    return result
