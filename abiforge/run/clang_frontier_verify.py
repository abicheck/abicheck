# SPDX-License-Identifier: Apache-2.0
"""Verify the final Clang interventions. Keep rejected flags out of L2 counts."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.clang_frontier import (
    LIMITS,
    TRIALS,
    Cell,
    cell_id,
    expected,
    options,
    representative,
    schedule,
)
from abiforge.model.option_mechanisms import classify
from abiforge.run.clang_abi_verify import argument_inventory, check_target
from abiforge.run.clang_routes_verify import combined

_CC = "CALLING_CONVENTION_CHANGED"
_CLEAN = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}
_REFUSED = {"verdict": "REFUSED", "kinds": ["ProfileMismatchError"], "findings": []}
_DIGEST = re.compile("[0-9a-f]{64}")


def _require(
    result: dict[str, Any], verdict: str, kind: str, subject: str, impact: str
) -> list[Any]:
    rows = result["findings"]
    hits = [f for f in rows if f[:3] == [kind, subject, impact]]
    if (
        result["verdict"] != verdict
        or len(hits) != 1
        or any(len(f) != 9 for f in rows)
        or result["kinds"] != sorted({f[0] for f in rows})
    ):
        raise ValueError(f"expected {verdict} with {kind} on {subject}")
    return hits[0]


def _layout(result: dict[str, Any], before: str, after: str) -> None:
    f = _require(result, "BREAKING", "TYPE_SIZE_CHANGED", "Packet", "BREAKING")
    if f[4:6] != [str(8 * int(v)) for v in (before, after)]:
        raise ValueError("size finding disagrees with provider")


def _grid_result(cell: Cell, result: dict[str, Any]) -> None:
    baseline = expected((0, 0, 0))
    now = expected(cell)
    if baseline == now and result != _CLEAN:
        raise ValueError("false positive on an unchanged profile")
    changed = set()
    for i, name in enumerate(("make", "add")):
        if baseline[i] != now[i]:
            row = _require(result, "BREAKING", _CC, name, "BREAKING")
            if row[4:6] != [baseline[i], now[i]]:
                raise ValueError("incorrect argument or return transport")
            changed.add(name)
    if changed != {f[1] for f in result["findings"] if f[0] == _CC}:
        raise ValueError("spurious calling convention finding")
    if baseline[2] != now[2]:
        _layout(result, baseline[2], now[2])
        for kind in ("TYPE_ALIGNMENT_CHANGED", "TYPE_FIELD_OFFSET_CHANGED"):
            f = _require(result, "BREAKING", kind, "Packet", "BREAKING")
            if f[4:6] != ["32", "64"]:
                raise ValueError("incorrect alignment or field offset")
    if len(result["findings"]) != len(changed) + 3 * cell[2]:
        raise ValueError("unexpected finding on i386")


def verify_grid(rows: dict[str, Any], full: bool) -> dict[str, int]:
    cells = schedule(full)
    domain = {cell_id(c) for c in cells}
    if rows.keys() != domain | {"old"}:
        raise ValueError("incomplete i386 domain")
    old = rows["old"]
    if (
        old["flags"] != list(options((0, 0, 0)))
        or old["witness"] != expected((0, 0, 0))
        or not _DIGEST.fullmatch(old["sha256"])
    ):
        raise ValueError("invalid i386 baseline")
    signatures = set()
    for cell in cells:
        row = rows[cell_id(cell)]
        if (
            row["flags"] != list(options(cell))
            or row["witness"] != expected(cell)
            or not _DIGEST.fullmatch(row["sha256"])
            or row["sha256"] == old["sha256"]
        ):
            raise ValueError(f"bad i386 measurement {cell}")
        _grid_result(cell, row["matched"])
        if row["default"] != _CLEAN:
            raise ValueError("revisit default i386 observations")
        canonical = rows[cell_id(representative(cell))]
        fields = ("sha256", "witness", "matched", "default")
        if any(row[f] != canonical[f] for f in fields):
            raise ValueError("i386 alias mismatch")
        signatures.add(json.dumps([row[f] for f in fields], sort_keys=True))
    if len(signatures) != 8:
        raise ValueError("i386 witnesses must separate eight keys")
    controls = sum(representative(c) == (0, 0, 0) for c in cells)
    return {
        "comparisons": len(cells),
        "controls": controls,
        "matched_breaks": len(cells) - controls,
        "missed_without_overrides": len(cells) - controls,
    }


def _classify(name: str, result: dict[str, Any], matched: bool) -> str:
    if name == "target":
        _layout(result, "8", "4")
        machine = _require(
            result, "BREAKING", "ELF_MACHINE_CHANGED", "ELF_HEADER", "BREAKING"
        )
        if machine[4:6] != ["EM_X86_64", "EM_386"]:
            raise ValueError("wrong ELF transition")
        return "breaking"
    if name == "language":
        if matched:
            if result != _REFUSED:
                raise ValueError("expected refusal across languages")
            return "refused"
        _require(result, "BREAKING", "FUNC_VISIBILITY_CHANGED", "f", "BREAKING")
        return "breaking"
    if name == "platform" and matched:
        _layout(result, "4", "8")
        return "breaking"
    if name == "legacy-delete":
        _require(
            result,
            "COMPATIBLE_WITH_RISK",
            "ALLOCATOR_REPLACEMENT_REMOVED",
            "<global-allocator>",
            "COMPATIBLE_WITH_RISK",
        )
        return "allocator-risk"
    if name in ("ignore", "seh"):
        _require(
            result,
            "COMPATIBLE",
            "IMPORTED_SYMBOL_REMOVED",
            "__gxx_personality_v0",
            "COMPATIBLE",
        )
        return "runtime-change"
    if result != _CLEAN:
        raise ValueError(f"unexpected {name} finding")
    return "missed" if name == "platform" else "control"


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    check_target(report["compiler"], report["target"])
    if (
        not report["help_options"]
        or "LLD 19." not in report["linker"]
        or type(report["full"]) is not bool
        or report["limits"] != LIMITS
        or report["trials"].keys() != {t.name for t in TRIALS}
    ):
        raise ValueError("incomplete toolchain or trial domain")
    counts: dict[str, Counter[str]] = {"matched": Counter(), "default": Counter()}
    grid = verify_grid(report["grid"], report["full"])
    tokens = {t for row in report["grid"].values() for t in row["flags"]}
    for trial in TRIALS:
        entry = report["trials"][trial.name]
        for i, key in enumerate(("old", "new")):
            provider = entry[key]
            if (
                provider["flags"] != trial.flags[i].split()
                or provider["witness"] != trial.values[i]
            ):
                raise ValueError(f"wrong {trial.name} provider")
            if trial.name == "sjlj" and i:
                if (
                    provider.get("status") != "missing-sjlj-runtime"
                    or "sha256" in provider
                    or entry["results"]
                ):
                    raise ValueError("invalid SJLJ link limit")
                continue
            if not _DIGEST.fullmatch(provider["sha256"]):
                raise ValueError("invalid ELF digest")
            tokens.update(t for t in provider["flags"] if t.startswith("-"))
        if trial.name == "sjlj":
            continue
        if entry["old"]["sha256"] == entry["new"]["sha256"]:
            raise ValueError("identical providers")
        for channel, count in counts.items():
            count[
                _classify(trial.name, entry["results"][channel], channel == "matched")
            ] += 1
    return {
        "i386": grid,
        "trials": {k: dict(v) for k, v in counts.items()},
        "inventory": argument_inventory(report["help_options"], sorted(tokens)),
        "link_limit": ["-fsjlj-exceptions"],
        "driver_limits": sorted(LIMITS),
    }


def verify(report: dict[str, Any], reference: dict[str, Any] | None = None) -> None:
    if report["summary"] != summarize(report):
        raise ValueError("incorrect summary")
    if reference is None:
        return
    verify(reference)
    if (
        report["full"]
        or not reference["full"]
        or any(
            report[k] != reference[k]
            for k in (
                "compiler",
                "target",
                "linker",
                "help_options",
                "trials",
                "limits",
            )
        )
    ):
        raise ValueError("inconsistent comparison")
    if any(v != reference["grid"][k] for k, v in report["grid"].items()):
        raise ValueError("independent i386 rebuild differs")


def coverage(
    report: dict[str, Any], routes: dict[str, Any], pairs: dict[str, Any]
) -> dict[str, Any]:
    """Count a spelling once. No credit for failed compilation, link or option inference."""
    verify(report)
    if not all(r["full"] for r in (report, routes, pairs)) or any(
        report[k] != routes[k] for k in ("compiler", "target", "linker", "help_options")
    ):
        raise ValueError("requires three full receipts on the same toolchain")
    previous = combined(routes, pairs)
    return ledger(report, previous)


def ledger(report: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    """Partition a shared inventory into measured, rejected and unclassified entries."""
    current = report["summary"]
    pending = set(previous["pending"]) & set(current["inventory"]["pending_candidates"])

    def advertised(field: str) -> set[str]:
        return set(
            argument_inventory(report["help_options"], current[field])[
                "advertised"
            ].values()
        )

    drivers = pending & advertised("driver_limits")
    link = pending & advertised("link_limit")
    return {
        "candidates": previous["candidates"],
        "linked": previous["candidates"] - len(pending),
        "driver_limits": sorted(drivers),
        "link_limits": sorted(link),
        "unclassified": sorted(pending - drivers - link),
    }


def candidate_dispositions(
    help_options: dict[str, list[str]], summary: dict[str, Any]
) -> dict[str, str]:
    """Give every advertised candidate one disposition for this replay."""
    candidates = classify(help_options, set())["pending_candidates"]
    blocked = {
        spelling: outcome
        for key, outcome in (
            ("driver_limits", "driver-limit"),
            ("link_limits", "link-limit"),
            ("unclassified", "unclassified"),
        )
        for spelling in summary[key]
    }
    if (
        len(candidates) != summary["candidates"]
        or not blocked.keys() <= set(candidates)
        or len(blocked)
        != sum(
            len(summary[key])
            for key in ("driver_limits", "link_limits", "unclassified")
        )
        or len(candidates) - len(blocked) != summary["linked"]
    ):
        raise ValueError("inconsistent Clang candidate partition")
    return {spelling: blocked.get(spelling, "linked") for spelling in candidates}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--routes", type=Path)
    parser.add_argument("--pairs", type=Path)
    parser.add_argument(
        "--inventory-json", type=Path, help="write per-spelling coverage"
    )
    args = parser.parse_args()
    if bool(args.routes) != bool(args.pairs) or (
        args.inventory_json and not args.pairs
    ):
        parser.error("pass both --routes and --pairs")
    report = json.loads(args.report.read_text())
    reference = json.loads(args.reference.read_text()) if args.reference else None
    verify(report, reference)
    print(report["summary"]["i386"], report["summary"]["trials"])
    if args.pairs:
        full = reference or report
        routes = json.loads(args.routes.read_text())
        pairs = json.loads(args.pairs.read_text())
        result = coverage(full, routes, pairs)
        print(result)
        if args.inventory_json:
            options = full["help_options"]
            dispositions = candidate_dispositions(options, result)
            sources = {
                "pairs": pairs["inventory"]["advertised"],
                "routes": routes["summary"]["inventory"]["advertised"],
                "frontier": full["summary"]["inventory"]["advertised"],
                "driver-limit": argument_inventory(
                    options, full["summary"]["driver_limits"]
                )["advertised"],
                "link-limit": argument_inventory(
                    options, full["summary"]["link_limit"]
                )["advertised"],
            }
            evidence: dict[str, dict[str, list[str]]] = {
                spelling: {} for spelling in dispositions
            }
            for source, arguments in sources.items():
                for argument, spelling in sorted(arguments.items()):
                    if spelling in evidence:
                        evidence[spelling].setdefault(source, []).append(argument)
            result_file = {
                "compiler": full["compiler"],
                "target": full["target"],
                "summary": result,
                "classified": result["candidates"] - len(result["unclassified"]),
                "dispositions": dispositions,
                "evidence": evidence,
            }
            args.inventory_json.write_text(
                json.dumps(result_file, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        if result["unclassified"]:
            raise SystemExit("unclassified driver candidates")


if __name__ == "__main__":
    main()
