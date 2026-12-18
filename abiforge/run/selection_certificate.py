# SPDX-License-Identifier: Apache-2.0
"""S1. Certify a minimum for three objectives on a complete D1 replay.

The six empirical fault sets are accepted as observations, never inferred
from layout. Separately, isolating offset and stride projects away signedness.
Keeping the exact Lean witnesses fixes that context too. No result here
authorizes removing a test from the actual checker campaign.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.checkers.detector_audit import AddressFacts
from abiforge.model.array_address import ADDRESS, Transition, address_witnesses
from abiforge.model.linux_coverage_map import LAYOUT_AXES
from abiforge.model.selection_certificate import Targets, check, propose, state
from abiforge.run.detector_audit import FAULTS, _acquisition, baseline_passed


def _reference(report: dict[str, Any]) -> list[Transition]:
    trials = report["trials"]
    if (
        report["operation"] != ADDRESS.operation
        or not baseline_passed(report)
        or any(
            row["matched"] is not True or row["corruption_rejected"] is not True
            for row in report["controls"].values()
        )
        or report["baseline"]["failed"] != 0
        or report["baseline"]["unknown"] != 0
    ):
        raise ValueError("incomplete D1 baseline or controls")
    pinned = address_witnesses()
    pairs = []
    for row in trials:
        old, new = state(row["old"]), state(row["new"])
        if (
            row["selected"] is not ((old, new) in pinned)
            or row["raw"]["status"] != "pass"
            or row["policy"]["status"] != "pass"
            or row["verdict"] != ("NO_CHANGE" if old == new else "BREAKING")
        ):
            raise ValueError("inconsistent D1 transition")
        pairs.append((old, new))
    states = {state(s) for s in product(*LAYOUT_AXES.values())}
    if set(pairs) != set(product(states, repeat=2)):
        raise ValueError("missing or duplicate directed transition")
    acquired = report["acquisition"]
    if (
        report["baseline"]["selected"] != len(pinned)
        or len(acquired) != len(states)
        or {state(row["state"]) for row in acquired} != states
    ):
        raise ValueError("inconsistent D1 acquisition or selection")
    for row in acquired:
        facts = AddressFacts(**row["facts"])
        if (
            any(type(value) is not int for value in row["facts"].values())
            or row["check"]["status"] != "pass"
            or _acquisition(state(row["state"]), facts).status != "pass"
        ):
            raise ValueError("missing or inconsistent D1 facts")
    return pairs


def _indices(values: Any, count: int) -> set[int]:
    if (
        not isinstance(values, list)
        or any(type(i) is not int or not 0 <= i < count for i in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError("invalid or duplicate fault index")
    return set(values)


def _objectives(report: dict[str, Any], pairs: list[Transition]) -> dict[str, Targets]:
    matrix = report["fault_matrix"]
    if set(matrix) != set(FAULTS):
        raise ValueError("incomplete D1 fault inventory")
    pins = address_witnesses()
    selected = {i for i, pair in enumerate(pairs) if pair in pins}
    faults = {}
    for name, stage in FAULTS.items():
        row = matrix[name]
        hits = _indices(row["detected_by"], len(pairs))
        if (
            not hits
            or row["stage"] != stage
            or _indices(row["selected_hits"], len(pairs)) != hits & selected
        ):
            raise ValueError(f"inconsistent or undetected fault: {name}")
        faults[name] = {pairs[i] for i in hits}
    lost = sorted(k for k, hits in faults.items() if hits.isdisjoint(pins))
    if sorted(report["lost_faults"]) != lost:
        raise ValueError("inconsistent D1 loss accounting")
    address = {
        **faults,
        "ignore-offset": {(a, b) for a, b in pairs if a[1] != b[1] and a[2] == b[2]},
        "ignore-stride": {(a, b) for a, b in pairs if a[1] == b[1] and a[2] != b[2]},
    }
    return {
        "faults": faults,
        "faults_and_address": address,
        "pinned": {**address, **{f"lean-{i}": {pin} for i, pin in enumerate(pins)}},
    }


def _problem(
    report: dict[str, Any],
) -> tuple[set[Transition], dict[str, Targets], dict[str, Any]]:
    try:
        pairs = _reference(report)
        objectives = _objectives(report, pairs)
        profile = {k: report[k] for k in ("compiler", "target", "standard", "backend")}
        if not all(isinstance(v, str) and v for v in profile.values()):
            raise ValueError("missing D1 profile")
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("malformed D1 report") from exc
    # Bind evidence to directed pairs, independent of storage order.
    incidence = {k: sorted(v) for k, v in objectives["pinned"].items()}
    header = {
        "operation": ADDRESS.operation,
        "profile": profile,
        "unit": "directed-transition",
        "candidates": len(pairs),
        "incidence_sha256": hashlib.sha256(
            json.dumps(incidence, sort_keys=True).encode()
        ).hexdigest(),
        "checker_transfer": "unproved",
        "retain_full_matrix": True,
    }
    return set(pairs), objectives, header


def verify(report: dict[str, Any], certificate: dict[str, Any]) -> None:
    """Replay membership, coverage and the lower bound without the optimizer."""
    domain, objectives, header = _problem(report)
    try:
        claims = certificate["objectives"]
        if certificate != {**header, "objectives": claims} or set(claims) != set(
            objectives
        ):
            raise ValueError("certificate scope mismatch")
        for name, targets in objectives.items():
            check(domain, targets, claims[name])
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("malformed certificate") from exc


def certify(report: dict[str, Any]) -> dict[str, Any]:
    """Return a checked finite certificate, or raise on insufficient evidence."""
    _, objectives, header = _problem(report)
    certificate = {
        **header,
        "objectives": {k: propose(v) for k, v in objectives.items()},
    }
    verify(report, certificate)
    return certificate


def main() -> int:
    """Verify saved certificates without running compilers or the optimizer."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audits", type=Path, nargs="+", help="saved audit.json files")
    args = parser.parse_args()
    for path in args.audits:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            certificate = data["selection_certificate"]
            verify(data["detector"], certificate)
            if (
                data["profile"] != certificate["profile"]
                or data["operation"] != certificate["operation"]
            ):
                raise ValueError("audit scope mismatch")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            parser.error(f"{path}: {exc}")
        print(
            json.dumps(
                {
                    "audit": str(path),
                    "minima": {
                        k: v["minimum"] for k, v in certificate["objectives"].items()
                    },
                    "unit": certificate["unit"],
                    "checker_transfer": certificate["checker_transfer"],
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
