# SPDX-License-Identifier: Apache-2.0
"""Verify the finite option replay independently of its compiler and checker.

One compulsory observation per changed subject. Compiler-selected export
loss is observable even at default flags. Do not give a profile refusal
credit, or infer a clean replacement from missing header flags.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.clang_abi import (
    PAIRS,
    Axis,
    Pair,
    expected,
    flags,
    representative,
    schedule,
)
from abiforge.model.option_mechanisms import classify
from abiforge.run.clang_abi_limits import LIMITS

_DIGEST = re.compile("[0-9a-f]{64}")
# Headers parsed at the default standard miss these gated declarations.
_ELF_ONLY = {"fast_path", "extension"}
# In these pairs changing the second switch changes the extraction profile.
_PROFILE = {"dispatch", "c-inline", "libstdcxx"}


def check_target(compiler: str, target: str) -> None:
    if (
        not re.search(r"\bclang version 19\.", compiler.lower())
        or not target.startswith("x86_64-")
        or not target.endswith("-linux-gnu")
    ):
        raise ValueError("requires a native Linux SysV AMD64 Clang 19 driver")


def inventory(options: dict[str, list[str]]) -> dict[str, Any]:
    """Only count advertised spellings with an executed argument; no inverse extrapolation."""
    concrete = sorted(
        {
            token
            for p in PAIRS
            for a in p.axes
            for option in a.flags
            for token in option.split()
        }
    )
    return argument_inventory(options, concrete)


def argument_inventory(
    options: dict[str, list[str]], concrete: list[str]
) -> dict[str, Any]:
    """Map executed driver arguments onto literal or parameterized help entries."""
    matches = {}
    for token in concrete:
        if token in options:
            matches[token] = token
        elif token.startswith("-Wl,") and "-Wl,<arg>" in options:
            matches[token] = "-Wl,<arg>"
        elif token[:2] in ("-D", "-U") and token[:2] in options:
            matches[token] = token[:2]
        elif "=" in token:
            name = token.partition("=")[0]
            for literal in sorted(options):
                if literal.startswith(name + "=<") and literal.endswith(">"):
                    matches[token] = literal
                    break
    routes = classify(options, set(matches.values()))
    return {
        "arguments": concrete,
        "advertised": matches,
        "unadvertised": sorted(set(concrete) - matches.keys()),
        "candidate_spellings": routes["basis"]["candidate"],
        "pending_candidates": routes["pending_candidates"],
    }


def _required(axis: Axis, default: bool) -> str | None:
    if not default or axis.kind is None:
        return axis.kind
    if axis.probe == "export" and axis.kind == "FUNC_REMOVED":
        return (
            "FUNC_REMOVED_ELF_ONLY"
            if axis.subject in _ELF_ONLY
            else "FUNC_VISIBILITY_CHANGED"
        )
    if axis.probe in ("export", "elf-size"):
        return axis.kind
    return None


def _check(
    pair: Pair, cell: tuple[int, int], result: dict[str, Any], *, default: bool
) -> str:
    label = f"{pair.name}/{cell}/{'default' if default else 'matched'}"
    if not default and pair.name in _PROFILE and representative(pair, cell)[1]:
        if result != {
            "verdict": "REFUSED",
            "kinds": ["ProfileMismatchError"],
            "findings": [],
        }:
            raise ValueError(f"{label}: expected an explicit profile refusal")
        return "refused"
    if not default and pair.name == "libstdcxx" and cell == (2, 0):
        findings = result["findings"]
        if (
            result["verdict"] != "COMPATIBLE"
            or result["kinds"] != ["TOOLCHAIN_FLAG_DRIFT"]
            or len(findings) != 1
            or findings[0][4] == findings[0][5]
            or findings[0][:3] != ["TOOLCHAIN_FLAG_DRIFT", "<toolchain>", "COMPATIBLE"]
        ):
            raise ValueError(f"{label}: expected a selector waiver")
        return "waiver"
    rows = result["findings"]
    if result["kinds"] != sorted({r[0] for r in rows}):
        raise ValueError(f"{label}: inconsistent findings")
    required = []
    missing = False
    for axis, old, new in zip(
        pair.axes, expected(pair, (0, 0)), expected(pair, cell), strict=True
    ):
        kind = _required(axis, default)
        if old == new or not kind:
            if old == new and any(
                r[1] == axis.subject and r[2] == "BREAKING" for r in rows
            ):
                raise ValueError(f"{label}: unchanged subject {axis.subject} flagged")
            missing |= bool(old != new and axis.kind)
            continue
        impact = (
            "COMPATIBLE_WITH_RISK" if kind == "CHAR_SIGNEDNESS_CHANGED" else "BREAKING"
        )
        required.append([kind, axis.subject, impact])
    for target in required:
        if sum(r[:3] == target for r in rows) != 1:
            raise ValueError(f"{label}: expected exactly one {target}, saw {rows}")
    verdict = "NO_CHANGE"
    if required:
        verdict = (
            "BREAKING"
            if any(t[2] == "BREAKING" for t in required)
            else "COMPATIBLE_WITH_RISK"
        )
    if result["verdict"] != verdict:
        raise ValueError(f"{label}: expected {verdict}, saw {result['verdict']}")
    if required:
        return "partial" if missing else "targeted"
    # Only the standard-only parse has a stable pre-existing visibility warning.
    if any(
        not (default and r[0] == "EXPORTED_NOT_PUBLIC" and r[1] in _ELF_ONLY)
        for r in rows
    ):
        raise ValueError(f"{label}: unexpected control finding {rows}")
    if missing:
        return "unobserved"
    return "clean-control"


def validate_pair(
    pair: Pair, data: dict[str, Any], *, full: bool
) -> dict[str, dict[str, int]]:
    cells = schedule(pair, full)
    rows = data["rows"]
    released = data["released"]
    if released["witness"] != list(expected(pair, (0, 0))) or not _DIGEST.fullmatch(
        released["sha256"]
    ):
        raise ValueError(f"{pair.name}: bad released provider")
    if rows.keys() != {f"{i}{j}" for i, j in cells}:
        raise ValueError(f"{pair.name}: incomplete row domain")
    if len({tuple(r["witness"]) for r in rows.values()}) != 4:
        raise ValueError(
            f"{pair.name}: compiler witnesses do not separate the four states"
        )
    signatures = {
        json.dumps(
            [r[f] for f in ("witness", "sha256", "matched", "default")], sort_keys=True
        )
        for r in rows.values()
    }
    if len(signatures) != len(schedule(pair, False)):
        raise ValueError(
            f"{pair.name}: measured joint partition differs from predicted size"
        )
    counts: dict[str, Counter[str]] = {"matched": Counter(), "default": Counter()}
    for i, j in cells:
        row = rows[f"{i}{j}"]
        if (
            row["flags"] != list(flags(pair, (i, j)))
            or row["witness"] != list(expected(pair, (i, j)))
            or not _DIGEST.fullmatch(row["sha256"])
            or row["sha256"] == released["sha256"]
        ):
            raise ValueError(
                f"{pair.name}/{i}{j}: options, witness or artifact mismatch"
            )
        a, b = representative(pair, (i, j))
        canonical = rows[f"{a}{b}"]
        for field in ("witness", "sha256", "matched", "default"):
            if row[field] != canonical[field]:
                raise ValueError(
                    f"{pair.name}/{i}{j}: {field} differs from representative {a}{b}"
                )
        for channel, count in counts.items():
            count[_check(pair, (i, j), row[channel], default=channel == "default")] += 1
    return {name: dict(count) for name, count in counts.items()}


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    check_target(report["compiler"], report["target"])
    if not report["help_options"] or report["inventory"] != inventory(
        report["help_options"]
    ):
        raise ValueError("inconsistent driver inventory")
    if report["limits"] != LIMITS:
        raise ValueError("incomplete driver limit checks")
    full = report["full"]
    if type(full) is not bool or report["pairs"].keys() != {
        pair.name for pair in PAIRS
    }:
        raise ValueError("incorrect Clang pair domain")
    totals: dict[str, Counter[str]] = {"matched": Counter(), "default": Counter()}
    for pair in PAIRS:
        counts = validate_pair(pair, report["pairs"][pair.name], full=full)
        for channel, count in totals.items():
            count.update(counts[channel])
    return {
        "pairs": len(PAIRS),
        "driver_limits": dict(Counter(report["limits"].values())),
        "measured": sum(len(schedule(p, full)) for p in PAIRS),
        "minimum_joint_keys": sum(len(schedule(p, False)) for p in PAIRS),
        "checked_full_projection": full,
        **{name: dict(count) for name, count in totals.items()},
    }


def verify(report: dict[str, Any], reference: dict[str, Any] | None = None) -> None:
    """Recompute counters. A fresh short replay can also check an exhaustive reference."""
    if summarize(report) != report["summary"]:
        raise ValueError("incorrect measurement summary")
    if reference is None:
        return
    verify(reference)
    if (
        report["full"]
        or not reference["full"]
        or any(reference[k] != report[k] for k in ("compiler", "target", "inventory"))
    ):
        raise ValueError("incompatible reference")
    for name, pair in report["pairs"].items():
        original = reference["pairs"][name]
        if pair["released"] != original["released"] or any(
            row != original["rows"][k] for k, row in pair["rows"].items()
        ):
            raise ValueError(
                f"{name}: independently rebuilt basis differs from reference"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    data = json.loads(args.report.read_text())
    verify(data, json.loads(args.reference.read_text()) if args.reference else None)
    print(data["summary"])


if __name__ == "__main__":
    main()
