# SPDX-License-Identifier: Apache-2.0
"""Recompute the unweighted coverage block from the tracked registry and receipts.

Run python -m formal.experiments.proof_coverage [--check | --write].
This counts model evaluations, fixtures and recorded comparisons. The theorem
statements and their scope are reviewed separately in the surrounding prose.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from functools import cache
from pathlib import Path

from abiforge import goal, pairs, variant_goal
from abiforge.model import space

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "formal/VERIFICATION_COVERAGE.md"
AUDIT = ROOT / "research/standard-space"
START = "<!-- proof-coverage:begin -->"
END = "<!-- proof-coverage:end -->"


@cache
def conflict(cls: str, std: str, context: str) -> bool:
    construct, edit = cls.split("/")
    # P0386R2 first admits inline variables in C++17.
    if cls == "variable/became_inline" and std in ("c++11", "c++14"):
        return True
    # A template declaration cannot have C linkage ([temp.pre]).
    # Variable templates first appear in C++14 (N3651). The baseline
    # point does not include declaration scope. Audit it independently.
    if construct == "template" and (
        context == "extern_c"
        or (edit == "variable_template_changed" and std == "c++11")
    ):
        return True
    point = space.Point(
        construct,
        "c++" if std.startswith("c++") else "c",
        std,
        "baseline",
        "gcc",
        "gcc",
        "headers.stripped.castxml",
        edit,
    )
    return bool(space.infeasible(point))


def summary() -> str:
    plan = variant_goal.scheduled()
    rows = [item for group in plan.values() for item in group]
    keys = {i.key for i in rows}
    generated = {i.key for i in variant_goal.written()}
    conflicts = {i.key for i in rows if conflict(i.cls, i.std, i.context)}
    computed = set(variant_goal.computed())
    measured = {i.key for cls in plan for i in variant_goal.measured(cls)}
    opened = {k for cls in plan for k in variant_goal.open_cells(cls)}
    if len(keys) != len(rows) or not (
        computed <= generated <= keys and opened <= measured <= generated
    ):
        raise ValueError("duplicate or unplanned API variant keys")
    by_class = [{i.key for i in group} for group in plan.values()]
    if not all(by_class):
        raise ValueError("a class with no variants cannot count as complete")
    modeled_classes = sum(group <= computed for group in by_class)
    passed = measured - opened
    checked_classes = sum(group <= computed and group <= passed for group in by_class)
    basis = [
        (r.cls, goal.seed_of(goal.operator(r.edit)).lang) for r in goal.lean_rows()
    ]
    if {cls for cls, _ in basis} - set(plan):
        raise ValueError("basis outside the variant registry")
    lines = [
        "| Language | Basis classes | Basis edits | Scheduled variants | Generated | Lean outcomes | Recorded passes | Open comparisons | Schedule conflicts |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for title, lang in (("C", "c"), ("C++", "c++"), ("Union", None)):
        base = [c for c, language in basis if lang is None or language == lang]
        selected = [i for i in rows if lang is None or i.is_c == (lang == "c")]
        subset = {i.key for i in selected}
        outcomes = len(subset & computed)
        counts = [
            len(set(base)),
            len(base),
            len(selected),
            len(subset & generated),
            f"{outcomes:,} ({outcomes / len(selected):.1%})" if selected else "0",
            len(subset & (measured - opened)),
            len(subset & opened),
            len(subset & conflicts),
        ]
        cells = [x if isinstance(x, str) else f"{x:,}" for x in counts]
        lines.append("| " + " | ".join([title, *cells]) + " |")

    with (AUDIT / "sysv-boundary-evidence.csv").open(encoding="utf-8", newline="") as f:
        evidence = list(csv.DictReader(f))
    with (AUDIT / "two-build-evidence.json").open(encoding="utf-8") as f:
        original = json.load(f)["classes"]
    statuses = Counter(info["status"] for info in original.values())
    if statuses.keys() != {
        "elf_only_sufficient",
        "artifact_matrix_measured",
        "external_context_demonstrated",
    }:
        raise ValueError("review the status categories in the two-build audit")
    totals = Counter(row["checker_coverage"] for row in evidence)
    slots = {row["slot"] for row in evidence}
    operations = {row["operation"] for row in evidence}
    unwritten = keys - generated
    pair_plan = set(pairs.weights())
    pair_generated = pairs.covered("generator")
    pair_modeled = pairs.covered("lean")
    pair_passed = pairs.covered("checker")
    if not pair_passed <= pair_modeled <= pair_generated <= pair_plan:
        raise ValueError("review pair coverage outside the previous stage")
    lines += [
        "",
        f"* **Single edits.** The registry has {len(goal.classes()):,} classes.",
        f"  {len(goal.receipt()):,} recorded edit/backend comparisons accompany the basis.",
        f"* **All scheduled variants of a class.** {modeled_classes:,} of {len(plan):,} classes",
        "  have a model outcome for every scheduled variant.",
        f"  In {checked_classes:,} classes every variant also has a recorded pass.",
        f"* **Generator backlog.** Of {len(unwritten):,} variants without a generator,",
        f"  {len(unwritten & conflicts):,} conflict with the baseline or declaration context and",
        f"  {len(unwritten - conflicts):,} have no recorded schedule conflict.",
        f"  {len(generated - computed):,} generated variants lack a Lean outcome and",
        f"  {len(generated - measured):,} lack a recorded comparison.",
        f"* **Interacting pairs.** Of {len(pair_plan):,} registered class pairs,",
        f"  {len(pair_generated):,} have composable edits,",
        f"  {len(pair_modeled):,} have model outcomes and",
        f"  {len(pair_passed):,} meet the paired checker criterion.",
        f"* **SysV boundary.** {len(evidence):,} fixtures map to {len(slots)} primary slots",
        f"  across {len(operations)} operations. The split is "
        + ", ".join(f"{n} {s}" for s, n in sorted(totals.items()))
        + ".",
        f"* **Original two-build audit.** Of {len(original):,} fixtures,",
        f"  {statuses['elf_only_sufficient']} use ELF alone,",
        f"  {statuses['artifact_matrix_measured']} use other artifact profiles and",
        f"  {statuses['external_context_demonstrated']} require external context.",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    block = summary()
    if not (args.check or args.write):
        print(block)
        return
    text = REPORT.read_text(encoding="utf-8")
    if (
        text.count(START) != 1
        or text.count(END) != 1
        or text.index(END) < text.index(START)
    ):
        raise SystemExit("expected exactly one marked coverage block")
    before = text.split(START)[0]
    after = text.split(END)[1]
    updated = before + START + "\n\n" + block + "\n\n" + END + after
    if args.write:
        REPORT.write_text(updated, encoding="utf-8")
    elif text != updated:
        raise SystemExit(
            "stale coverage block, run python -m formal.experiments.proof_coverage --write"
        )


if __name__ == "__main__":
    main()
