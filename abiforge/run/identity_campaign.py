# SPDX-License-Identifier: Apache-2.0
"""Does every finding name the entity that changed, however it is written?

``python -m abiforge.run.identity_campaign OUT``. For each scenario of
``model.identity_fixtures`` and each compiler, measurements first establish
that the edit changes only its owner and that each rewrite changes nothing.
abicheck then has to agree with these measurements, report no change for a
rewrite, and report the same findings for the edit whichever rewrite the old
or the new side went through and however often it is asked.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from abiforge.checkers.claim_reports import compare_libraries, from_json, to_report
from abiforge.model.claim_fixtures import Pair, Side
from abiforge.model.claims import Verification
from abiforge.model.identity_fixtures import SCENARIOS, Scenario
from abiforge.run.claim_campaign import DRIVERS, build, judge
from abiforge.run.claim_observers import Built

Finding = tuple[str, ...]


@dataclass(frozen=True)
class Result:
    scenario: str
    toolchain: str
    comparisons: int
    problems: tuple[str, ...]


def findings(report: dict[str, Any]) -> Counter[Finding]:
    """What a report says, without the ids and locations a rewrite may move.

    Numbers stay. A rewrite may respell a type, so a type counts as itself or
    as another spelling, and ``claim_verifier`` checks what it stands for.
    """

    return Counter(
        (
            c.kind,
            c.entity,
            c.slot,
            str(c.old),
            str(c.new),
            str(c.decision),
        )
        for c in from_json(report)
    )


def owners(result: Verification) -> frozenset[str]:
    return frozenset(key.entity for key in result.differences)


def attribution(scenario: Scenario, result: Verification) -> list[str]:
    """Problems with who changed, by measurement and by report."""
    out = []
    if owners(result) != scenario.owner:
        out.append(f"fixture: measured {sorted(owners(result))}")
    if not result.agrees:
        bad = [f"{c.status} {c.claim}" for c in result.checks
               if c.status in ("contradicted", "conflicting_evidence")]  # fmt: skip
        bad += [f"omitted {o.key}" for o in result.omissions]
        out.append(f"report disagrees with measurements: {bad[:3]}")
    out += [
        f"sibling named: {check.claim.kind} {name}"
        for check in result.checks
        for name in scenario.siblings
        if name in (check.claim.entity, check.entity)
    ]
    return out


def _run(job: tuple[Scenario, str, Path]) -> Result:
    scenario, toolchain, root = job
    work = root / toolchain / scenario.name
    built: dict[tuple[bool, str], Built] = {}

    def side(edited: bool, variant: str = "") -> Built:
        key = (edited, variant)
        if key not in built:
            text: Side = scenario.side(edited=edited, variant=variant)
            if toolchain == "clang":
                # By default clang leaves out records it saw used by pointer
                # only, and the measurements here need every definition.
                text = replace(text, flags=("-fstandalone-debug",))
            pair = Pair(scenario.name, "identity", text, text, scenario.lang)
            name = f"{'new' if edited else 'old'}-{variant or 'plain'}"
            made = build(pair, text, work / name, toolchain)
            # Nor is it a flag a consumer, of any compiler, must repeat.
            built[key] = replace(made, flags=())
        return built[key]

    problems: list[str] = []
    report, result = judge(side(False), side(True), work / "judge")["full"]
    problems += attribution(scenario, result)
    expected = findings(report)
    if not expected:
        problems.append("the edit is not reported")
    verdict = report["verdict"]
    if verdict == "NO_CHANGE" or result.understated(verdict):
        problems.append(f"the edit is judged {verdict}")
    count = 1

    def compare(old: Built, new: Built) -> dict[str, Any]:
        nonlocal count
        count += 1
        return to_report(
            compare_libraries((old.library, [old.header]), (new.library, [new.header]))
        )

    # The second reading of the same inputs is served by warm caches.
    again = compare(side(False), side(True))
    if (again["verdict"], findings(again)) != (verdict, expected):
        problems.append("a repeated comparison differs")
    for variant in scenario.variants():
        same, seen = judge(side(False), side(False, variant), work / f"same-{variant}")[
            "full"
        ]
        count += 1
        if seen.differences:
            problems.append(f"fixture: {variant} changes {sorted(owners(seen))}")
        if same["verdict"] != "NO_CHANGE" or findings(same):
            problems.append(f"{variant}: {same['verdict']} {list(findings(same))[:3]}")
        for label, old, new in (
            ("new", side(False), side(True, variant)),
            ("old", side(False, variant), side(True)),
        ):
            edited = compare(old, new)
            got = findings(edited)
            if edited["verdict"] != verdict:
                problems.append(f"{variant} on the {label} side: {edited['verdict']}")
            if got != expected:
                diff = list((got - expected) + (expected - got))
                problems.append(f"{variant} on the {label} side: {diff[:3]}")
    return Result(scenario.name, toolchain, count, tuple(problems))


def run(
    root: Path,
    toolchains: tuple[str, ...],
    scenarios: tuple[Scenario, ...] = SCENARIOS,
    jobs: int = 4,
) -> list[Result]:
    work = [(s, t, root) for t in toolchains for s in scenarios]
    with ProcessPoolExecutor(jobs) as pool:
        return list(pool.map(_run, work))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("out", type=Path, help="new output directory")
    parser.add_argument("--toolchain", action="append", choices=sorted(DRIVERS))
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True)
    toolchains = tuple(args.toolchain or [t for t in DRIVERS if shutil.which(t)])
    results = run(args.out.resolve(), toolchains, jobs=args.jobs)
    receipt = {
        "schema": 1,
        "scenarios": len(SCENARIOS),
        "results": len(results),
        "comparisons": sum(r.comparisons for r in results),
        "failures": [asdict(r) for r in results if r.problems],
    }
    (args.out / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, indent=2))
    return 0 if results and not receipt["failures"] else 1


if __name__ == "__main__":
    sys.exit(main())
