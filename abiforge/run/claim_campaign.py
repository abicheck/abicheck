# SPDX-License-Identifier: Apache-2.0
"""Check abicheck reports against independent measurements of real libraries.

``python -m abiforge.run.claim_campaign OUT`` builds every pair of
``model.claim_fixtures`` with each installed compiler, compares it with
abicheck and has ``model.claim_verifier`` judge the report. ``--check`` does
the same for two libraries and headers you supply. Either way the abicheck
verdict is unchanged: the result is a separate, versioned sidecar.

A pair's facts must also show the edit it is named for. A changed pair with no
measured change, or a control with one, fails the run rather than passing
with nothing checked.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Any

from abiforge.checkers.claim_reports import compare_libraries, from_json, to_report
from abiforge.model.claim_fixtures import Pair, Side, pairs
from abiforge.model.claim_rules import CLAIM_RULES
from abiforge.model.claim_verifier import verify
from abiforge.model.claims import Verification
from abiforge.run.claim_observers import Built, observe

#: What abicheck may see: (debug information, public headers). The observers
#: always measure the full build, so a weaker lane shows what a report misses.
LANES = {
    "full": (True, True),
    "debug": (True, False),
    "headers": (False, True),
    "binary": (False, False),
}
#: How an unchanged pair may be judged. A bare binary confirms nothing.
_CLEAN = {
    **dict.fromkeys(LANES, {"NO_CHANGE"}),
    "binary": {"NO_CHANGE", "UNCONFIRMED"},
}
#: Verdicts that tell a reader nothing breaks. None may stand over a measured
#: change the report leaves out, whatever evidence the lane had.
_POSITIVE = {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}
DRIVERS = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}


@dataclass(frozen=True)
class Outcome:
    pair: str
    family: str
    toolchain: str
    lane: str
    verdict: str
    problem: str
    verification: Verification

    @property
    def ok(self) -> bool:
        """Full evidence must agree outright. Less may omit, never misstate."""
        if self.problem:
            return False
        if self.lane == "full":
            return self.verification.agrees
        counts = self.verification.counts()
        return not (
            counts["contradicted"]
            or counts["conflicting_evidence"]
            or counts["conflicts"]
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair": self.pair,
            "family": self.family,
            "toolchain": self.toolchain,
            "lane": self.lane,
            "verdict": self.verdict,
            "problem": self.problem,
            "verification": self.verification.to_dict(),
        }


def build(pair: Pair, side: Side, work: Path, toolchain: str) -> Built:
    """Compile one side with debug information, as a consumer would get it."""
    work.mkdir(parents=True)
    header = work / f"api.{pair.suffix}"
    header.write_text(side.header, encoding="utf-8")
    cxx = pair.lang == "c++"
    sources = []
    for i, text in enumerate((side.source, *side.more_sources)):
        source = work / f"api{i or ''}.{'cpp' if cxx else 'c'}"
        source.write_text(f'#include "{header.name}"\n{text}', encoding="utf-8")
        sources.append(str(source))
    library = work / "libapi.so"
    # Not every toolchain adds one by default. Without it two stripped sides with
    # equal code are the same file, and "no change" is then a true answer.
    link = ["-Wl,--build-id"]
    if side.version_script:
        script = work / "api.map"
        script.write_text(side.version_script, encoding="utf-8")
        link += [f"-Wl,--version-script={script}"]
    driver = DRIVERS[toolchain][cxx]
    subprocess.run(
        [
            driver,
            "-g",
            "-shared",
            "-fPIC",
            *side.flags,
            *link,
            *sources,
            "-o",
            str(library),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return Built(library, header, pair.lang, side.flags, driver)


def _visible(side: Built, debug: bool, work: Path) -> Path:
    """The library as the lane shows it: itself, or a stripped copy."""
    if debug:
        return side.library
    work.mkdir(parents=True)
    out = work / side.library.name
    subprocess.run(
        ["strip", "--strip-unneeded", "-o", str(out), str(side.library)],
        check=True,
        timeout=120,
    )
    return out


def judge(
    old: Built, new: Built, work: Path, lanes: Iterable[str] = ("full",)
) -> dict[str, tuple[dict[str, Any], Verification]]:
    """abicheck's report on *old* -> *new* per lane, and the answer to it."""
    before = observe(old, "old", work / "observe-old")
    after = observe(new, "new", work / "observe-new")
    out = {}
    for lane in lanes:
        report = _report(old, new, work / f"lane-{lane}", *LANES[lane])
        out[lane] = (
            report,
            verify(
                (*before.evidence, *after.evidence),
                from_json(report),
                public=before.public | after.public,
                gaps=(*before.gaps, *after.gaps),
            ),
        )
    return out


def _report(
    old: Built, new: Built, work: Path, debug: bool, headers: bool
) -> dict[str, Any]:
    before, after = (
        (_visible(side, debug, work / name), [side.header] if headers else [])
        for name, side in (("old", old), ("new", new))
    )
    return to_report(compare_libraries(before, after))


def _run_pair(job: tuple[Pair, str, Path, tuple[str, ...]]) -> list[Outcome]:
    pair, toolchain, root, lanes = job
    work = root / toolchain / pair.name
    old = build(pair, pair.old, work / "old", toolchain)
    new = build(pair, pair.new, work / "new", toolchain)
    out = []
    for lane, (report, result) in judge(old, new, work, lanes).items():
        verdict = str(report["verdict"])
        problem = ""
        if result.differences and pair.unchanged:
            problem = "control pair differs"
        elif not result.differences and not pair.unchanged:
            problem = "observers saw no change"
        elif pair.unchanged and verdict not in _CLEAN[lane]:
            problem = f"control pair judged {verdict}"
        elif result.omissions and verdict in _POSITIVE:
            problem = f"judged {verdict} over a measured change it does not report"
        elif worse := result.understated(verdict):
            problem = f"judged {verdict} over its own {worse.claim.kind}"
        out.append(
            Outcome(pair.name, pair.family, toolchain, lane, verdict, problem, result)
        )
    return out


def run(
    root: Path,
    toolchains: Iterable[str],
    selected: Iterable[Pair] | None = None,
    jobs: int = 4,
    lanes: tuple[str, ...] = ("full",),
) -> tuple[Outcome, ...]:
    work = [
        (pair, toolchain, root, lanes)
        for toolchain in toolchains
        for pair in (pairs() if selected is None else selected)
    ]
    with ProcessPoolExecutor(jobs) as pool:
        return tuple(chain.from_iterable(pool.map(_run_pair, work)))


def summary(outcomes: tuple[Outcome, ...]) -> dict[str, Any]:
    """Counts with fixed denominators, kinds with a rule and with a real case."""
    claims: Counter[str] = Counter()
    checked: set[str] = set()
    unsupported: set[str] = set()
    for outcome in outcomes:
        claims.update(outcome.verification.counts())
        for check in outcome.verification.checks:
            if check.status == "independently_checked":
                checked.add(check.claim.kind)
            elif check.status == "unsupported":
                unsupported.add(check.claim.kind)
    return {
        "schema": 1,
        "comparisons": len(outcomes),
        "ok": sum(o.ok for o in outcomes),
        "controls": sum(o.verdict == "NO_CHANGE" for o in outcomes),
        "counts": dict(claims),
        "kinds_with_rule": len(CLAIM_RULES),
        "kinds_checked": sorted(checked),
        "rules_without_case": sorted(CLAIM_RULES.keys() - checked),
        "kinds_unsupported": sorted(unsupported),
        "failures": [o.to_dict() for o in outcomes if not o.ok],
    }


def _explain(result: Verification) -> list[str]:
    lines = []
    for check in result.checks:
        lines.append(
            f"  {check.status}: {check.claim.kind} {check.claim.entity}"
            f"{' ' + check.claim.slot if check.claim.slot else ''}: {check.reason}"
            f" (reported {check.claim.old} -> {check.claim.new},"
            f" measured {check.old} -> {check.new})"
        )
    lines += [
        f"  omitted: {o.key.entity} {o.key.aspect} {o.key.slot}: {o.old} -> {o.new}"
        for o in result.omissions
    ]
    lines += [f"  conflict: {k.entity} {k.aspect} {k.slot}" for k in result.conflicts]
    lines += [f"  gap: {gap}" for gap in result.gaps]
    return lines


def _unjudged(counts: Mapping[str, int]) -> str:
    """The claims exit 0 says nothing about."""
    return (
        f"not judged: {counts['insufficient_evidence']} for want of evidence,"
        f" {counts['unsupported']} without a rule"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])  # type: ignore[union-attr]
    parser.add_argument("out", type=Path, help="new directory for builds and receipts")
    parser.add_argument("--toolchain", action="append", choices=sorted(DRIVERS))
    parser.add_argument("--pair", action="append", help="only this pair")
    parser.add_argument("--lane", action="append", choices=LANES, help="default: full")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument(
        "--check",
        nargs=4,
        type=Path,
        metavar=("OLD_SO", "OLD_H", "NEW_SO", "NEW_H"),
        help="judge two libraries of your own instead",
    )
    parser.add_argument("--lang", choices=("c", "c++"), default="c++")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True)
    root = args.out.resolve()
    if args.check:
        old, old_h, new, new_h = (p.resolve() for p in args.check)
        report, result = judge(
            Built(old, old_h, args.lang), Built(new, new_h, args.lang), root
        )["full"]
        (root / "claims.json").write_text(
            json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8"
        )
        print(f"abicheck: {report['verdict']}; independently agrees: {result.agrees}")
        print("\n".join([*_explain(result), _unjudged(result.counts())]))
        return 0 if result.agrees else 1
    toolchains = args.toolchain or [t for t in DRIVERS if shutil.which(t)]
    selected = [p for p in pairs() if not args.pair or p.name in args.pair]
    if args.pair and len(selected) != len(set(args.pair)):
        parser.error("unknown --pair")
    start = time.monotonic()
    outcomes = run(root, toolchains, selected, args.jobs, tuple(args.lane or ("full",)))
    receipt = summary(outcomes)
    (root / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    (root / "claims.json").write_text(
        json.dumps([o.to_dict() for o in outcomes], indent=1) + "\n", encoding="utf-8"
    )
    for outcome in outcomes:
        if not outcome.ok:
            print(
                f"FAIL {outcome.toolchain}/{outcome.pair}/{outcome.lane}: {outcome.problem}"
            )
            print("\n".join(_explain(outcome.verification)))
    print(
        f"{receipt['ok']}/{receipt['comparisons']} comparisons agree,"
        f" {len(receipt['kinds_checked'])}/{receipt['kinds_with_rule']} rules exercised,"
        f" {time.monotonic() - start:.0f} s"
    )
    print(_unjudged(receipt["counts"]))
    return 0 if outcomes and receipt["ok"] == receipt["comparisons"] else 1


if __name__ == "__main__":
    sys.exit(main())
