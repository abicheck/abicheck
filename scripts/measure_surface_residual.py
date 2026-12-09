#!/usr/bin/env python3
"""Measure the surface differences no finding explains (ADR-096 slice S1).

For each pair of snapshots, compute the checker-independent structural
diff (``abicheck.compare.surface_delta``) and the findings ``compare()``
reports, then count which differences no finding refers to. The output is
a measurement, not a gate: it changes no exit code, report or default.

Matching a finding to a difference is a deliberate approximation until
ADR-096 D2 gives each kind a declared coverage: a difference counts as
explained when some finding's ``symbol``, ``qualified_name``,
``caused_by_type`` or ``affected_symbols`` names an entity on the
difference's identity chain (mangled name, qualified name or leaf name).
It can over-credit (a finding about ``foo`` explains every field of
``foo``), so the residual it reports is a lower bound.

Inputs:

* ``--pair OLD.json NEW.json`` — snapshots already dumped (repeatable);
* ``--catalog`` — build each ``catalog/cases/caseNN_*`` with the
  conventional ``v1.c/v1.h/v2.c/v2.h`` (or ``.cpp/.hpp``) layout, dump both
  sides with their header and measure. Cases with any other layout are
  listed as skipped, never silently dropped.

Usage:

    python scripts/measure_surface_residual.py --catalog --json out.json
    python scripts/measure_surface_residual.py --pair a.json b.json
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from abicheck.checker import compare  # noqa: E402
from abicheck.compare.surface_delta import (  # noqa: E402
    SurfaceDifference,
    entity_names,
    surface_differences,
)
from abicheck.serialization import load_snapshot  # noqa: E402


@dataclass
class PairResult:
    name: str
    verdict: str = ""
    findings: int = 0
    finding_kinds: list[str] = field(default_factory=list)
    differences: int = 0
    explained: int = 0
    unexplained: list[SurfaceDifference] = field(default_factory=list)
    error: str | None = None


#: Provisional kind -> field coverage for differences that carry no entity
#: name (a whole ``elf.needed`` list, a scalar). This is the first input to
#: ADR-096 D2 (slice S2), kept here until kinds declare it themselves: a
#: finding of the kind explains every difference in the section whose field
#: path starts with one of the prefixes.
KIND_FIELD_COVERAGE: dict[str, tuple[str, ...]] = {
    "needed_added": ("binary:elf.needed",),
    "needed_removed": ("binary:elf.needed",),
    "needed_order_changed": ("binary:elf.needed",),
    "symbol_version_required_added": ("binary:elf.versions_required",),
    "symbol_version_required_added_compat": ("binary:elf.versions_required",),
    "symbol_version_required_removed": ("binary:elf.versions_required",),
    "runtime_floor_raised": ("binary:elf.versions_required",),
    "imported_symbol_added": ("binary:elf.imports",),
    "imported_symbol_removed": ("binary:elf.imports",),
}


def _kind_covers(kinds: set[str], d: SurfaceDifference) -> bool:
    where = d.section + ":" + ".".join(p for p in (*d.entity[1:2], d.field_path) if p)
    return any(
        where.startswith(prefix)
        for kind in kinds
        for prefix in KIND_FIELD_COVERAGE.get(kind, ())
    )


def _finding_names(changes: Iterable[Any]) -> set[str]:
    names: set[str] = set()
    for c in changes:
        for value in (c.symbol, getattr(c, "qualified_name", None), c.caused_by_type):
            if value:
                names.add(str(value))
                names.add(str(value).rsplit("::", 1)[-1])
        for sym in c.affected_symbols or ():
            names.add(str(sym))
    return names


def measure(name: str, old_path: Path, new_path: Path) -> PairResult:
    result = PairResult(name)
    try:
        old, new = load_snapshot(old_path), load_snapshot(new_path)
        diff = compare(old, new)
    except Exception as exc:  # measurement: record, never hide
        result.error = f"{type(exc).__name__}: {exc}"
        return result
    result.verdict = diff.verdict.value
    result.findings = len(diff.changes)
    result.finding_kinds = sorted({c.kind.value for c in diff.changes})
    named = _finding_names(diff.changes)
    diffs = surface_differences(
        json.loads(old_path.read_text()), json.loads(new_path.read_text())
    )
    result.differences = len(diffs)
    for d in diffs:
        if entity_names(d) & named or _kind_covers(set(result.finding_kinds), d):
            result.explained += 1
        else:
            result.unexplained.append(d)
    return result


def _case_sources(case: Path) -> tuple[str, str, str, str, str] | None:
    for src, hdr, cc in (
        (".c", ".h", "gcc"),
        (".cpp", ".hpp", "g++"),
        (".cpp", ".h", "g++"),
    ):
        files = [case / f"v{v}{ext}" for v in (1, 2) for ext in (src, hdr)]
        if all(f.is_file() for f in files):
            return cc, *(str(f) for f in files)  # type: ignore[return-value]
    return None


def _dump(cc: str, src: str, hdr: str, work: Path, tag: str) -> Path:
    lib = work / f"lib{tag}.so"
    subprocess.run(
        [cc, "-shared", "-fPIC", "-g", "-O0", "-w", "-o", str(lib), src],
        check=True,
        capture_output=True,
    )
    out = work / f"{tag}.json"
    subprocess.run(
        [sys.executable, "-m", "abicheck", "dump", str(lib), "-H", hdr, "-o", str(out)],
        check=True,
        capture_output=True,
    )
    return out


def measure_catalog(only: list[str]) -> tuple[list[PairResult], list[str]]:
    results: list[PairResult] = []
    skipped: list[str] = []
    for case in sorted((ROOT / "catalog" / "cases").glob("case*")):
        if only and not any(o in case.name for o in only):
            continue
        layout = _case_sources(case)
        if layout is None:
            skipped.append(case.name)
            continue
        cc, s1, h1, s2, h2 = layout
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            try:
                a = _dump(cc, s1, h1, work, "v1")
                b = _dump(cc, s2, h2, work, "v2")
            except subprocess.CalledProcessError as exc:
                err = (exc.stderr or b"").decode(errors="replace").strip().splitlines()
                results.append(
                    PairResult(
                        case.name, error=f"build/dump failed: {err[-1] if err else exc}"
                    )
                )
                continue
            results.append(measure(case.name, a, b))
    return results, skipped


def _field_class(d: SurfaceDifference) -> str:
    family = d.entity[1] if len(d.entity) > 1 else ""
    leaf = d.field_path.split(".")[0] if d.field_path else f"<{d.kind} record>"
    return f"{d.section}.{family}:{leaf}"


def _summary(results: list[PairResult], skipped: list[str]) -> dict[str, Any]:
    ok = [r for r in results if r.error is None]
    classes = Counter(_field_class(d) for r in ok for d in r.unexplained)
    return {
        "pairs_measured": len(ok),
        "pairs_failed": {r.name: r.error for r in results if r.error},
        "pairs_skipped_layout": skipped,
        "differences": sum(r.differences for r in ok),
        "explained": sum(r.explained for r in ok),
        "unexplained": sum(len(r.unexplained) for r in ok),
        "pairs_with_unexplained": sum(1 for r in ok if r.unexplained),
        "silent_pairs": [r.name for r in ok if r.findings == 0 and r.differences > 0],
        "unexplained_by_field": dict(classes.most_common()),
        "pairs": [
            {
                "name": r.name,
                "verdict": r.verdict,
                "findings": r.findings,
                "finding_kinds": r.finding_kinds,
                "differences": r.differences,
                "explained": r.explained,
                "unexplained": [
                    {
                        "entity": list(d.entity),
                        "field": d.field_path,
                        "kind": d.kind,
                        "old": d.old,
                        "new": d.new,
                    }
                    for d in r.unexplained
                ],
            }
            for r in ok
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--pair", nargs=2, action="append", metavar=("OLD", "NEW"), default=[]
    )
    ap.add_argument(
        "--catalog", action="store_true", help="build and measure catalog/cases"
    )
    ap.add_argument(
        "--only", action="append", default=[], help="catalog case name substring"
    )
    ap.add_argument("--json", type=Path, help="write the full measurement here")
    args = ap.parse_args(argv)
    if not args.pair and not args.catalog:
        ap.error("give --pair or --catalog")
    if args.catalog and not (shutil.which("gcc") and shutil.which("castxml")):
        ap.error("--catalog needs gcc and castxml on PATH")

    results = [measure(f"{a} -> {b}", Path(a), Path(b)) for a, b in args.pair]
    skipped: list[str] = []
    if args.catalog:
        cat, skipped = measure_catalog(args.only)
        results += cat
    summary = _summary(results, skipped)
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(
        f"pairs measured {summary['pairs_measured']}, failed {len(summary['pairs_failed'])}, "
        f"skipped (layout) {len(skipped)}"
    )
    print(
        f"differences {summary['differences']}: explained {summary['explained']}, "
        f"unexplained {summary['unexplained']} in {summary['pairs_with_unexplained']} pairs"
    )
    print(f"pairs with differences but zero findings: {len(summary['silent_pairs'])}")
    for name in summary["silent_pairs"]:
        print(f"  {name}")
    print("unexplained differences by field (top 25):")
    for cls, n in list(summary["unexplained_by_field"].items())[:25]:
        print(f"  {n:5d}  {cls}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
