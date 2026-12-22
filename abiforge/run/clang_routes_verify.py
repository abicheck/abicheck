# SPDX-License-Identifier: Apache-2.0
"""Check directed Clang upgrades and the projection of a complete replay."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.clang_routes import ROUTES, Route, refusal, representative, schedule
from abiforge.run.clang_abi_verify import (
    argument_inventory,
    check_target,
    verify as verify_previous,
)


def _outcome(
    route: Route, i: int, j: int, result: dict[str, Any], default: bool
) -> str:
    """Require each diagnostic on the affected symbol and in the correct direction."""
    if not default and refusal(route, (i, j)):
        if result != {
            "verdict": "REFUSED",
            "kinds": ["ProfileMismatchError"],
            "findings": [],
        }:
            raise ValueError("expected an explicit profile refusal")
        return "refused-control" if i % 2 == j % 2 else "refused-change"
    rows = result["findings"]
    if any(len(f) != 9 for f in rows) or result["kinds"] != sorted(
        {r[0] for r in rows}
    ):
        raise ValueError("inconsistent finding evidence")
    verdict = result["verdict"]

    def require(kind: str, symbol: str, impact: str, level: str) -> list[Any]:
        hits = [
            r
            for r in rows
            if r[:3] == [kind, symbol, impact]
            and (route.probe != "offset" or r[3] == "a")
        ]
        if len(hits) != 1 or verdict != level:
            raise ValueError(
                f"expected {kind} on {symbol} with {impact} and verdict {level}"
            )
        return hits[0]

    control = i % 2 == j % 2 or route.probe == "private"
    if control or (default and route.probe in ("size", "offset")):
        warnings = {
            ("PUBLIC_NOT_EXPORTED", route.subject),
            ("PUBLIC_TO_INTERNAL_DEPENDENCY", "Packet"),
            ("EXPORTED_NOT_PUBLIC", LLVM_NAME),
        }
        if verdict != "NO_CHANGE" or any(
            (f[0], f[1]) not in warnings or f[2] != "COMPATIBLE_WITH_RISK" for f in rows
        ):
            raise ValueError("unexpected control or default diagnostic")
        return "control" if control else "unobserved"
    if route.probe in ("size", "offset"):
        kind = (
            "TYPE_SIZE_CHANGED"
            if route.probe == "size"
            else "TYPE_FIELD_OFFSET_CHANGED"
        )
        finding = require(kind, route.subject, "BREAKING", "BREAKING")
        if finding[4:6] != [str(8 * int(route.values[k % 2])) for k in (i, j)]:
            raise ValueError("layout finding differs from measured bits")
    elif route.probe == "stdlib":
        old, new = (
            (route.subject, LLVM_NAME) if i % 2 == 0 else (LLVM_NAME, route.subject)
        )
        if default:
            require(
                "FUNC_REMOVED_ELF_ONLY" if i % 2 else "FUNC_VISIBILITY_CHANGED",
                old,
                "BREAKING",
                "BREAKING",
            )
        else:
            require("FUNC_REMOVED", old, "BREAKING", "BREAKING")
            require("FUNC_ADDED", new, "COMPATIBLE", "BREAKING")
        require(
            "STDLIB_IMPLEMENTATION_CHANGED",
            "__stdlib_implementation",
            "COMPATIBLE_WITH_RISK",
            "BREAKING",
        )
    elif route.name == "delete":
        kind = (
            "ALLOCATOR_REPLACEMENT_ADDED" if i % 2 else "ALLOCATOR_REPLACEMENT_REMOVED"
        )
        require(
            kind, "<global-allocator>", "COMPATIBLE_WITH_RISK", "COMPATIBLE_WITH_RISK"
        )
        return "allocator-risk"
    elif i % 2:
        require("FUNC_EXPORT_ADDED", route.subject, "COMPATIBLE", "COMPATIBLE")
        return "compatible-addition"
    else:
        require("FUNC_VISIBILITY_CHANGED", route.subject, "BREAKING", "BREAKING")
    return "breaking"


LLVM_NAME = "_Z6acceptPKNSt3__112basic_stringIcNS_11char_traitsIcEENS_9allocatorIcEEEE"


def validate_route(
    route: Route, data: dict[str, Any], full: bool
) -> dict[str, Counter[str]]:
    cells = schedule(route, full)
    providers = data["providers"]
    rows = data["rows"]
    keys = {
        name + str(cell[n]) for n, name in enumerate(("old", "new")) for cell in cells
    }
    if providers.keys() != keys or rows.keys() != {f"{i}{j}" for i, j in cells}:
        raise ValueError("incomplete schedule")
    for key, provider in providers.items():
        index = int(key[-1])
        if (
            provider["choice"] != route.choices[index]
            or provider["witness"] != route.values[index % 2]
            or not re.fullmatch("[0-9a-f]{64}", provider["sha256"])
        ):
            raise ValueError("incorrect driver receipt")
    counts: dict[str, Counter[str]] = {"matched": Counter(), "default": Counter()}
    signatures = set()

    def observation(i: int, j: int) -> str:
        old, new = providers["old" + str(i)], providers["new" + str(j)]
        if old["sha256"] == new["sha256"]:
            raise ValueError("identical released and replacement providers")
        return json.dumps(
            [
                old["witness"],
                old["sha256"],
                new["witness"],
                new["sha256"],
                rows[f"{i}{j}"],
            ],
            sort_keys=True,
        )

    for i, j in cells:
        sig = observation(i, j)
        if sig != observation(*representative(route, (i, j))):
            raise ValueError(f"{i}{j} diverged from representative")
        signatures.add(sig)
        for channel, count in counts.items():
            count[
                _outcome(route, i, j, rows[f"{i}{j}"][channel], channel == "default")
            ] += 1
    if len(signatures) != len(schedule(route, False)):
        raise ValueError("observations do not separate the proposed keys")
    return counts


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    check_target(report["compiler"], report["target"])
    if not report["help_options"] or "LLD 19." not in report["linker"]:
        raise ValueError("missing Clang or LLD inventory")
    full = report["full"]
    if type(full) is not bool or report["routes"].keys() != {r.name for r in ROUTES}:
        raise ValueError("incorrect route domain")
    totals: dict[str, Counter[str]] = {"matched": Counter(), "default": Counter()}
    tokens = set()
    builds = 0
    for route in ROUTES:
        data = report["routes"][route.name]
        try:
            counts = validate_route(route, data, full)
        except ValueError as e:
            raise ValueError(f"{route.name}: {e}") from e
        for c in totals:
            totals[c].update(counts[c])
        builds += len(data["providers"])
        for p in data["providers"].values():
            tokens.update(t for t in p["choice"].split() if t.startswith("-"))
    return {
        "routes": len(ROUTES),
        "builds": builds,
        "comparisons": sum(totals["matched"].values()),
        "outcomes": {k: dict(v) for k, v in totals.items()},
        "inventory": argument_inventory(report["help_options"], sorted(tokens)),
    }


def verify(report: dict[str, Any], reference: dict[str, Any] | None = None) -> None:
    if summarize(report) != report["summary"]:
        raise ValueError("summary mismatch")
    if reference is None:
        return
    verify(reference)
    if (
        report["full"]
        or not reference["full"]
        or any(
            report[k] != reference[k]
            for k in ("compiler", "target", "linker", "help_options")
        )
    ):
        raise ValueError("incompatible reference")
    for name, data in report["routes"].items():
        for field in ("providers", "rows"):
            if any(
                reference["routes"][name][field][k] != v for k, v in data[field].items()
            ):
                raise ValueError(f"{name}: {field} changed on independent rebuild")


def combined(report: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    verify(report)
    verify_previous(previous)
    if any(report[k] != previous[k] for k in ("compiler", "target", "help_options")):
        raise ValueError("inconsistent Clang inventories")
    prior = previous["inventory"]
    current = report["summary"]["inventory"]
    pending = sorted(
        set(prior["pending_candidates"]) & set(current["pending_candidates"])
    )
    return {
        "candidates": prior["candidate_spellings"],
        "exercised": prior["candidate_spellings"] - len(pending),
        "additional": sorted(set(prior["pending_candidates"]) - set(pending)),
        "pending": pending,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument(
        "--previous",
        type=Path,
        help="Receipt from abiforge.run.clang_abi on the same compiler",
    )
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    reference = json.loads(args.reference.read_text()) if args.reference else None
    verify(report, reference)
    print(report["summary"]["outcomes"])
    if args.previous:
        print(combined(reference or report, json.loads(args.previous.read_text())))


if __name__ == "__main__":
    main()
