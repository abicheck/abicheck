# SPDX-License-Identifier: Apache-2.0
"""Reduce measured two-build comparisons to minimal artifact profiles."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from itertools import combinations
from typing import Any

from abicheck.policy.exit_decision_precedence import EXIT_EVIDENCE_CONTRACT_ERROR

Profile = frozenset[str]
_DIAGNOSTIC_FIELDS = (
    "kind",
    "symbol",
    "field_name",
    "old_value",
    "new_value",
    "description",
)
_CONTROL_VERDICTS = {"NO_CHANGE", "UNCONFIRMED", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}


def _diagnostics(report: Mapping[str, Any], kind: str, symbol: str | None) -> list[str]:
    return sorted(
        json.dumps([row.get(field) for field in _DIAGNOSTIC_FIELDS])
        for row in report["findings"]
        if row["kind"] == kind and (symbol is None or row["symbol"] == symbol)
    )


def _proper_subsets(profile: Profile) -> Iterable[Profile]:
    atoms = sorted(profile)
    for count in range(len(atoms)):
        for subset in combinations(atoms, count):
            yield frozenset(subset)


def classify_profiles(
    axes: tuple[str, ...],
    controls: Iterable[Mapping[str, Any]],
    breaks: Iterable[Mapping[str, Any]],
    reference: Profile,
    kind: str,
    verdict: str,
    *,
    symbol: str | None = None,
) -> dict[str, Any]:
    """Certify a measured minimum only after observing all proper subsets.

    A row represents a normal CLI comparison at one exact availability
    profile. ELF is intrinsic to each build. Supplemental artifacts are
    named with their side, for example ``old.DWARF``. Unavailable rows and
    missing comparisons leave their profiles unresolved.
    """
    if len(set(axes)) != len(axes) or not reference <= set(axes):
        raise ValueError("reference and profile axes must be unambiguous")

    def index(rows: Iterable[Mapping[str, Any]]) -> dict[Profile, Mapping[str, Any]]:
        result: dict[Profile, Mapping[str, Any]] = {}
        for row in rows:
            flags = row["flags"]
            if len(flags) != len(axes) or any(
                not isinstance(flag, bool) for flag in flags
            ):
                raise ValueError("comparison flags must match the declared axes")
            profile = frozenset(
                axis for axis, on in zip(axes, flags, strict=True) if on
            )
            if profile in result:
                raise ValueError(f"duplicate comparison profile: {sorted(profile)}")
            result[profile] = row
        return result

    before, after = index(controls), index(breaks)
    valid = {
        profile
        for profile in before.keys() & after.keys()
        if before[profile]["status"] == after[profile]["status"] == "compared"
    }
    if reference not in valid:
        raise ValueError(
            "reference needs both a compatible control and a replacement report"
        )
    target = _diagnostics(after[reference], kind, symbol)
    if (
        not target
        or after[reference]["verdict"] != verdict
        or before[reference]["verdict"] not in _CONTROL_VERDICTS
        or any(
            report[reference].get("exit") == EXIT_EVIDENCE_CONTRACT_ERROR
            for report in (before, after)
        )
        or _diagnostics(before[reference], kind, symbol)
    ):
        raise ValueError(
            "reference must distinguish the replacement from its compatible control"
        )

    sufficient = {
        profile
        for profile in valid
        if before[profile]["verdict"] in _CONTROL_VERDICTS
        and not _diagnostics(before[profile], kind, symbol)
        and all(
            report[profile].get("exit") != EXIT_EVIDENCE_CONTRACT_ERROR
            for report in (before, after)
        )
        and after[profile]["verdict"] == verdict
        and _diagnostics(after[profile], kind, symbol) == target
    }
    minima, unresolved = [], []
    for profile in sorted(
        sufficient, key=lambda current: (len(current), sorted(current))
    ):
        if any(other < profile for other in sufficient):
            continue
        missing = sum(subset not in valid for subset in _proper_subsets(profile))
        inputs = sorted(profile)
        if missing:
            unresolved.append({"inputs": inputs, "unobserved_subsets": missing})
        else:
            minima.append(inputs)
    return {
        "reference_kind": kind,
        "minimal_exact_profiles": minima,
        "sufficient_profiles_with_incomplete_subsets": unresolved,
        "valid_pairs": len(valid),
        "exact_matches": len(sufficient),
    }
