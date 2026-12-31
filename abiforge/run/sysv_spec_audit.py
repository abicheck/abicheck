# SPDX-License-Identifier: Apache-2.0
"""Verify local AMD64 clause references and report remaining specification gaps."""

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
SOURCE_HASH = "2d42f2ab76b99a3b8456e6bc07e18314e85991119f72db90ca1175328e27b705"
MARKERS = re.compile(rb"must|shall|required|may not|prohibited|not permit", re.I)


def _read(name: str) -> list[dict[str, str]]:
    with (ROOT / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def audit(rows: list[dict[str, str]], source: bytes | None = None) -> dict[str, Any]:
    if source is not None and hashlib.sha256(source).hexdigest() != SOURCE_HASH:
        raise ValueError("unexpected revision of low-level-sys-info.tex")
    lines = source.splitlines(keepends=True) if source is not None else []
    families = {r["rule"] for r in _read("sysv-boundary-rules.csv")}
    interactions = {
        r["rule"] for r in _read("sysv-obligations.csv") if r["kind"] == "interaction"
    }
    seen: set[str] = set()
    covered: set[int] = set()
    candidates: set[str] = set()
    for row in rows:
        name = row["clause"]
        lo, hi = int(row["first_line"]), int(row["last_line"])
        if name in seen or not 1 <= lo <= hi <= 2648:
            raise ValueError(f"duplicate ID or invalid source span: {name}")
        seen.add(name)
        if any(not value.strip() for k, value in row.items() if k != "rule"):
            raise ValueError(f"missing premise, requirement or reason: {name}")
        if row["status"] not in {"mapped", "open", "excluded"}:
            raise ValueError(f"unknown status: {name}")
        if row["force"] not in {"rule", "definition", "advice", "example"}:
            raise ValueError(f"unknown normative force: {name}")
        rule = row["rule"]
        if not rule and row["status"] == "mapped":
            raise ValueError(f"missing rule: {name}")
        if rule:
            parts = rule.split("×")
            if not set(parts) <= families:
                raise ValueError(f"unknown family: {name}")
            if len(parts) > 1 and rule not in interactions:
                candidates.add(rule)
        digest = row["digest"]
        if not re.fullmatch("[0-9a-f]{64}", digest) or (
            lines and hashlib.sha256(b"".join(lines[lo - 1 : hi])).hexdigest() != digest
        ):
            raise ValueError(f"source digest mismatch: {name}")
        covered.update(range(lo, hi + 1))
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
        markers = {i for i, line in enumerate(lines, 1) if MARKERS.search(line)}
        result.update(
            marker_lines=len(markers), unindexed_markers=sorted(markers - covered)
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help="pinned low-level-sys-info.tex, unmodified LF bytes"
    )
    path = parser.parse_args().source
    result = audit(_read("sysv-amd64-clauses.csv"), path.read_bytes() if path else None)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["unregistered_compositions"] or result.get("unindexed_markers"):
        raise SystemExit(1)
