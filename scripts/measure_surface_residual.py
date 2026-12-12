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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from abicheck.checker import compare  # noqa: E402
from abicheck.compare.surface_coverage import classify_coverage  # noqa: E402
from abicheck.compare.surface_delta import (  # noqa: E402
    SurfaceDifference,
    surface_differences,
)
from abicheck.compare.template_instance_absence import (  # noqa: E402
    TemplateInstanceAbsence,
)
from abicheck.model.stdlib_surface import stdlib_namespaces_excluded  # noqa: E402
from abicheck.policy.public_surface_closure import resolve_public_surface  # noqa: E402
from abicheck.serialization import load_snapshot  # noqa: E402


@dataclass
class PairResult:
    name: str
    verdict: str = ""
    findings: int = 0
    finding_kinds: list[str] = field(default_factory=list)
    differences: int = 0
    explained: int = 0
    out_of_scope: Counter[str] = field(default_factory=Counter)
    by_rule: Counter[str] = field(default_factory=Counter)
    unexplained: list[SurfaceDifference] = field(default_factory=list)
    error: str | None = None


def uninstantiated_specializations(old: Any, new: Any) -> set[str]:
    """Old specializations the compare pipeline does not call removed
    (``TemplateInstanceAbsence``), by canonical identity."""
    absence = TemplateInstanceAbsence(new, old)
    return {
        rec.qualified_name or rec.name
        for rec in old.declarations.types
        if absence.specialization_vanished(rec)
    }


def reachability_scoping_available(surfaces: Any) -> bool:
    """Whether "unreached" may mean "not public" on these surfaces.

    Only with real typed roots on every side, as the policy layer requires
    (``surface._demote_by_reachability``): an export-table-only surface (a PE
    whose header scoping fell back to the export table) reaches nothing, so
    every record would look private.
    """
    return all(s.resolvable and s.has_typed_roots for s in surfaces)


def nonpublic_type_identities(snaps: Any, surfaces: Any) -> set[str]:
    """Records and enums the public-surface closure reaches on neither side.

    Each is named by its canonical identity (``qualified_name or name``), the
    spelling coverage subjects and record-keyed extensions use; castxml's
    bare ``name`` is what ``all_types`` holds. ``public_types`` holds both
    spellings, and a record public under either is public.
    """
    public: set[str] = set().union(*(s.public_types for s in surfaces))
    out: set[str] = set()
    for snap in snaps:
        for rec in (*snap.declarations.types, *snap.declarations.enums):
            if (rec.qualified_name or rec.name) in public or rec.name in public:
                continue
            out.add(rec.qualified_name or rec.name)
            # The structural diff labels a record by its entity id, whose
            # scope omits inline namespaces (``fmt::detail`` for
            # ``fmt::v12::detail``); name the record that way too.
            if (
                spelling := entity_id_spelling(getattr(rec, "entity_id", None))
            ) is not None:
                out.add(spelling)
    return out


def entity_id_spelling(entity_id: Any) -> str | None:
    """``scope::leaf`` of a named-scope entity id, else ``None``."""
    if entity_id is None or not entity_id.leaf_name:
        return None
    names = [getattr(seg, "name", None) for seg in entity_id.scope]
    if not all(isinstance(n, str) and n for n in names):
        return None
    return "::".join((*names, entity_id.leaf_name))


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
    diffs = surface_differences(
        json.loads(old_path.read_text()), json.loads(new_path.read_text())
    )
    result.differences = len(diffs)
    excl = stdlib_namespaces_excluded(old, new)
    aliases = {
        alias
        for snap in (old, new)
        for table in (snap.declarations.typedefs, snap.declarations.typedefs_qualified)
        for alias in (table or {})
    }
    surfaces = [resolve_public_surface(snap) for snap in (old, new)]
    nonpublic_types = (
        nonpublic_type_identities((old, new), surfaces)
        if reachability_scoping_available(surfaces)
        else None
    )
    for cov in classify_coverage(
        diffs,
        diff.changes,
        exclude_stdlib_namespaces=excl,
        typedef_surface=aliases,
        nonpublic_types=nonpublic_types,
        uninstantiated_specializations=uninstantiated_specializations(old, new),
    ):
        if cov.explained:
            result.explained += 1
            result.by_rule[cov.rule or ""] += 1
        elif cov.out_of_scope:
            result.out_of_scope[cov.scope_reason or ""] += 1
        else:
            result.unexplained.append(cov.difference)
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
        "explained_by_rule": dict(sum((r.by_rule for r in ok), Counter())),
        "out_of_scope": dict(sum((r.out_of_scope for r in ok), Counter())),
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
                "out_of_scope": dict(r.out_of_scope),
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
    print(f"explained by rule: {summary['explained_by_rule']}")
    print(
        f"out of scope, by reason (not counted as explained): {summary['out_of_scope']}"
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
