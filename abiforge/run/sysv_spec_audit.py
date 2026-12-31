# SPDX-License-Identifier: Apache-2.0
"""Verify local AMD64 and Itanium clause references and report remaining specification gaps."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2] / "research/standard-space"
ITANIUM_HASH = "f342de5630d98f208f165cb3231554f4850d1b7af3397c219aa642a340b684bf"
SOURCE_HASH = "2d42f2ab76b99a3b8456e6bc07e18314e85991119f72db90ca1175328e27b705"
MARKERS = re.compile(rb"must|shall|required|may not|prohibited|not permit", re.I)


def _read(name: str) -> list[dict[str, str]]:
    with (ROOT / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _validate_clause(
    row: dict[str, str], seen: set[str], lines: list[bytes], span: range
) -> range:
    name = row["clause"]
    lo, hi = int(row["first_line"]), int(row["last_line"])
    if name in seen or not span.start <= lo <= hi < span.stop:
        raise ValueError(f"duplicate ID or invalid source span: {name}")
    seen.add(name)
    if any(not value.strip() for k, value in row.items() if k != "rule"):
        raise ValueError(f"missing premise, requirement or reason: {name}")
    if row["status"] not in {"mapped", "open", "excluded"}:
        raise ValueError(f"unknown status: {name}")
    if row["force"] not in {"rule", "definition", "advice", "example"}:
        raise ValueError(f"unknown normative force: {name}")
    digest = row["digest"]
    if not re.fullmatch("[0-9a-f]{64}", digest) or (
        lines and hashlib.sha256(b"".join(lines[lo - 1 : hi])).hexdigest() != digest
    ):
        raise ValueError(f"source digest mismatch: {name}")
    return range(lo, hi + 1)


def audit(
    rows: list[dict[str, str]], source: bytes | None = None, *, itanium: bool = False
) -> dict[str, Any]:
    expected = ITANIUM_HASH if itanium else SOURCE_HASH
    span = range(1814, 2187) if itanium else range(1, 2649)
    if source is not None and hashlib.sha256(source).hexdigest() != expected:
        raise ValueError("unexpected revision of ABI source")
    lines = source.splitlines(keepends=True) if source is not None else []
    families = {r["rule"] for r in _read("sysv-boundary-rules.csv")}
    interactions = {
        r["rule"] for r in _read("sysv-obligations.csv") if r["kind"] == "interaction"
    }
    seen: set[str] = set()
    covered: set[int] = set()
    candidates: set[str] = set()
    for row in rows:
        positions = _validate_clause(row, seen, lines, span)
        if itanium and not covered.isdisjoint(positions):
            raise ValueError("overlapping Itanium passages")
        covered.update(positions)
        name = row["clause"]
        rule = row["rule"]
        if not rule and row["status"] == "mapped":
            raise ValueError(f"missing rule: {name}")
        if rule:
            parts = rule.split("×")
            if not set(parts) <= families:
                raise ValueError(f"unknown family: {name}")
            if len(parts) > 1 and rule not in interactions:
                candidates.add(rule)
    if itanium and covered != set(span):
        raise ValueError("gap in Itanium passages")
    result = {
        "clauses": len(seen),
        "by_force": {
            kind: dict(Counter(r["status"] for r in rows if r["force"] == kind))
            for kind in ("rule", "definition", "advice", "example")
        },
        "unregistered_compositions": sorted(candidates),
        "open": [r["clause"] for r in rows if r["status"] == "open"],
        "source_verified": bool(lines),
    }
    if lines:
        # A cross-check of editorial markers, never a test for exhaustiveness.
        markers = {
            i for i, line in enumerate(lines, 1) if i in span and MARKERS.search(line)
        }
        result.update(
            marker_lines=len(markers), unindexed_markers=sorted(markers - covered)
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        help="pinned low-level-sys-info.tex or abi.html, unmodified LF bytes",
    )
    parser.add_argument("--itanium", action="store_true", help="audit Itanium ABI §2.6")
    args = parser.parse_args()
    edition = "itanium" if args.itanium else "amd64"
    result = audit(
        _read(f"sysv-{edition}-clauses.csv"),
        args.source.read_bytes() if args.source else None,
        itanium=args.itanium,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["unregistered_compositions"] or result.get("unindexed_markers"):
        raise SystemExit(1)
