# SPDX-License-Identifier: Apache-2.0
"""Generate libraries, edit them and hold abicheck's report to measurements.

``python -m abiforge.run.generated_edits OUT --seed 0 --cases 40``. For each
case a seed proposes declarations, every compiler prunes the ones it refuses,
and an edit scenario produces the other side. ``claim_verifier`` judges the
report against measured facts, and a client built on the old library is loaded
with the new one and recompiled against its header.

Outcomes are kept apart: ``agree``, ``discrepancy`` (saved as a replayable
artifact and reduced), ``rejected`` (no valid library or edit within the
budget), ``unsupported`` (the observers cannot measure this case) and
``failed`` (a tool crashed). Only ``agree`` is a pass and only ``discrepancy``
is a finding about abicheck.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from abiforge.model.claim_fixtures import Pair, Side
from abiforge.model.claims import Claim, Verification
from abiforge.model.generated_library import (
    NEUTRAL,
    OPERATIONS,
    SCENARIOS,
    SCHEMA,
    Inapplicable,
    Json,
    apply,
    generate_library,
    propose_edit,
    render,
    restoring_edit,
)
from abiforge.run.claim_campaign import DRIVERS, build, judge
from abiforge.run.reduce_failure import Axes, Failure, Reduction, reduce

CAMPAIGN = "abiforge.generated_edits/1"
_POSITIVE = {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}
_STATUSES = ("agree", "discrepancy", "rejected", "unsupported", "failed")


@dataclass(frozen=True)
class Budget:
    """Every bound of one run. ``seconds`` stops new cases, never a running one."""

    cases: int = 40
    seconds: float = 600.0
    declarations: int = 9
    proposals: int = 40
    compiles: int = 60
    compile_seconds: float = 30.0
    reduction_trials: int = 48
    reductions: int = 5
    jobs: int = 4


class BuildRefused(Exception):
    """The compiler or the linker did not build a side."""


class Rejected(Exception):
    """No valid program was found within the budget."""


class Compiler:
    """Syntax checks by every toolchain, counted against the budget."""

    def __init__(self, toolchains: tuple[str, ...], budget: Budget) -> None:
        self.toolchains = toolchains
        self.left = budget.compiles
        self.timeout = budget.compile_seconds
        self.refused = 0

    def _diagnose(self, library: Json, driver: str, work: Path) -> str | None:
        """The first refused declaration's id, or ``None`` when all compile."""
        out = render(library)
        cxx = library["lang"] == "c++"
        header = work / ("api.hpp" if cxx else "api.h")
        header.write_text(out.side.header, encoding="utf-8")
        for i, text in enumerate((out.side.source, *out.side.more_sources)):
            if self.left <= 0:
                raise Rejected("compile budget spent")
            self.left -= 1
            source = work / f"unit{i}.{'cpp' if cxx else 'c'}"
            source.write_text(f'#include "{header.name}"\n{text}', encoding="utf-8")
            done = subprocess.run(
                # ISO rules only. A GNU extension such as a pointer to an
                # undeclared enum is no baseline: CastXML 0.8.0 crashes on it.
                [
                    driver,
                    "-pedantic-errors",  # -w would silence these errors
                    *library["flags"],
                    "-fsyntax-only",
                    source.name,
                ],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
            if done.returncode == 0:
                continue
            for name, line in re.findall(
                r"^(\S+?):(\d+):\d+: (?:fatal )?error", done.stderr, re.M
            ):
                ids = out.header_ids if name.endswith(header.name) else out.unit_ids[i]
                offset = 1 if name.endswith(header.name) else 2
                if 0 <= int(line) - offset < len(ids):
                    return ids[int(line) - offset]
            raise Rejected(f"undiagnosed: {done.stderr[:200]}")
        return None

    def _drivers(self, library: Json) -> list[str]:
        cxx = library["lang"] == "c++"
        return [DRIVERS[t][cxx] for t in self.toolchains]

    def accepts(self, library: Json) -> bool:
        with tempfile.TemporaryDirectory() as scratch:
            return all(
                self._diagnose(library, driver, Path(scratch)) is None
                for driver in self._drivers(library)
            )

    def prune(self, library: Json) -> Json:
        """Drop refused declarations until every compiler takes the rest."""
        with tempfile.TemporaryDirectory() as scratch:
            for driver in self._drivers(library):
                while bad := self._diagnose(library, driver, Path(scratch)):
                    kept = [d for d in library["decls"] if d["id"] != bad]
                    library = {**library, "decls": kept}
                    self.refused += 1
            # A later compiler's drop may invalidate what an earlier one took.
            if not library["decls"] or not self.accepts(library):
                raise Rejected("no declaration survived")
        return library


def _edit(
    rng: random.Random, library: Json, ops: Iterable[str], compiler: Compiler,
    number: int, proposals: int,
) -> tuple[Json, Json]:  # fmt: skip
    """A valid edit and its result. Proposals the compiler refuses are dropped."""
    choices = sorted(ops)  # A set's own order differs between processes.
    for attempt in range(proposals):
        op = rng.choice(choices)
        try:
            edit = propose_edit(rng, library, op, 10 * number + attempt % 10)
            result = apply(library, edit)
        except Inapplicable:
            continue
        if result == library or not result["decls"]:
            continue
        if compiler.accepts(result):
            return edit, result
        compiler.refused += 1
    raise Rejected("no valid edit")


def generate_case(
    seed: int, index: int, toolchains: tuple[str, ...], budget: Budget
) -> Json:
    """Case *index* of *seed*, a function of its arguments and the compilers."""
    rng = random.Random(f"{CAMPAIGN}:{seed}:{index}")
    lang = "c++" if index % 2 else "c"
    scenario = SCENARIOS[(index // 2) % len(SCENARIOS)]
    compiler = Compiler(toolchains, budget)
    base = compiler.prune(generate_library(rng, lang, budget.declarations))
    breaking = [op for op in OPERATIONS if op not in NEUTRAL]
    edits: list[Json] = []
    current = base

    def step(ops: Iterable[str]) -> None:
        nonlocal current
        edit, current = _edit(
            rng, current, ops, compiler, len(edits) + 1, budget.proposals
        )
        edits.append(edit)

    if scenario in ("single", "inverse", "unknown", "cancellation"):
        step(breaking)
        if scenario == "cancellation":
            edits.append(restoring_edit(base, edits[0]))
    elif scenario in ("ordered_pair", "reversed_pair"):
        step(breaking)
        step(breaking)
        if scenario == "reversed_pair":
            try:
                swapped = apply(apply(base, edits[1]), edits[0])
            except Inapplicable as e:
                raise Rejected("the edits do not commute") from e
            if not compiler.accepts(swapped):
                raise Rejected("the reversed order does not compile")
            edits.reverse()
    elif scenario == "multiple":
        for _ in range(3):
            step(breaking)
    elif scenario == "twin":
        step(breaking)
        step(NEUTRAL)
    else:
        step(NEUTRAL)
    return {
        "schema": SCHEMA,
        "campaign": CAMPAIGN,
        "seed": seed,
        "index": index,
        "scenario": scenario,
        "library": base,
        "edits": edits,
        "refused": compiler.refused,
    }


def libraries(case: Json) -> tuple[Json, Json]:
    """The compared sides of a case."""
    new = case["library"]
    for edit in case["edits"]:
        new = apply(new, edit)
    old = case["library"]
    return (new, old) if case["scenario"] == "inverse" else (old, new)


def _finding(claim: Claim) -> tuple[str, ...]:
    return tuple(
        str(v)
        for v in (claim.kind, claim.entity, claim.slot, claim.old, claim.new,
                  claim.decision)
    )  # fmt: skip


#: Nothing contradicts the report, but one of the observers had no answer.
_NO_CLIENT = "the client does not work with its own library"


@dataclass(frozen=True)
class Client:
    loads: bool
    recompiles: bool


def _client(old: Json, new: Json, work: Path, driver: str) -> Client | None:
    """Load a client of *old* with *new*, and compile it against *new*'s header.

    ``None`` when the client does not work with its own library.
    """
    cxx = old["lang"] == "c++"
    source = work / ("client.cpp" if cxx else "client.c")
    header = "api.hpp" if cxx else "api.h"
    source.write_text(f'#include "{header}"\n{render(old).client}', encoding="utf-8")

    def compiled(side: str, *extra: str) -> bool:
        return (
            subprocess.run(
                [driver, "-w", f"-I{work / side}", source.name, *extra],
                cwd=work,
                capture_output=True,
                timeout=60,
                check=False,
            ).returncode
            == 0
        )

    def runs(side: str) -> bool:
        return (
            subprocess.run(
                ["./client"],
                cwd=work,
                env={"LD_LIBRARY_PATH": str(work / side), "LD_BIND_NOW": "1"},
                capture_output=True,
                timeout=30,
                check=False,
            ).returncode
            == 0
        )

    # A bare DT_NEEDED name lets the search path choose the version.
    link = [f"-L{work / 'old'}", "-lapi", "-Wl,--allow-shlib-undefined", "-o", "client"]
    if not compiled("old", *link) or not runs("old"):
        return None
    return Client(runs("new"), compiled("new", "-fsyntax-only"))


@dataclass(frozen=True)
class Judged:
    status: str
    verdict: str = ""
    failure: Failure | None = None
    detail: str = ""
    measured: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()


def _compare(
    old: Json, new: Json, work: Path, toolchain: str, lane: str
) -> tuple[dict[str, Any], Verification]:
    pair = Pair(
        "case", "generated", render(old).side, render(new).side, lang=old["lang"]
    )
    try:
        sides = [
            build(pair, side, work / name, toolchain)
            for name, side in (("old", pair.old), ("new", pair.new))
        ]
    except subprocess.CalledProcessError as e:
        raise BuildRefused(str(e.stderr)[:300]) from e
    return judge(sides[0], sides[1], work, (lane,))[lane]


def _first_failure(
    case: Json, result: Verification, verdict: str, client: Client | None
) -> tuple[Failure, str] | None:
    """The first way in which the report departs from what was observed."""

    def failed(
        rule: str, owner: str, expected: str, observed: str, detail: str
    ) -> tuple[Failure, str]:
        return Failure("report", rule, owner, (expected,), (observed,)), detail

    unknown = case["scenario"] == "unknown"
    for check in result.checks:
        if check.status == "contradicted":
            return failed(
                check.claim.kind,
                check.entity or check.claim.entity,
                check.reason,
                "reported",
                f"{check.claim} but measured {check.old} -> {check.new}",
            )
    if result.omissions and (not unknown or verdict in _POSITIVE):
        o = result.omissions[0]
        return failed(
            o.rule, o.key.entity, "a finding", "none", f"{o.key}: {o.old} -> {o.new}"
        )
    neutral = all(e["op"] in NEUTRAL for e in case["edits"])
    if (neutral or case["scenario"] == "cancellation") and verdict not in {
        "NO_CHANGE",
        "COMPATIBLE",
    }:
        return failed("verdict", "library", "no change", verdict, "neutral edit")
    if worse := result.understated(verdict):
        return failed(
            "verdict",
            worse.entity or worse.claim.entity,
            f"at least {worse.claim.decision}",
            verdict,
            f"the report's own {worse.claim.kind} was checked",
        )
    if client and not client.loads and verdict in _POSITIVE:
        return failed("client", "loader", "BREAKING", verdict, "old client cannot load")
    if client and not client.recompiles and verdict == "NO_CHANGE":
        return failed(
            "client", "source", "a finding", verdict, "old client does not compile"
        )
    return None


def judge_case(case: Json, work: Path, toolchain: str) -> Judged:
    """Build, compare and classify one case."""
    try:
        old, new = libraries(case)
    except Inapplicable as e:
        return Judged("rejected", detail=str(e))
    lane = "binary" if case["scenario"] == "unknown" else "full"
    try:
        report, result = _compare(old, new, work, toolchain, lane)
    except BuildRefused as e:
        # A tool that fails after both builds is no property of the program.
        return Judged("rejected", detail=f"build: {e}")
    except ValueError as e:
        # The observers refuse a program whose facts they cannot separate.
        return Judged("unsupported", detail=str(e)[:300])
    verdict = str(report["verdict"])
    kinds = tuple(sorted({c.claim.kind for c in result.checks}))
    measured = tuple(f"{k.entity} {k.aspect} {k.slot}" for k in result.differences)
    if result.conflicts:
        return Judged("unsupported", verdict, detail=f"sources: {result.conflicts[0]}")
    driver = DRIVERS[toolchain][old["lang"] == "c++"]
    client = _client(old, new, work, driver)
    found = _first_failure(case, result, verdict, client)
    if found is None and case["scenario"] == "twin":
        # The neutral edits of a twin may not change a single finding.
        plain = case["library"]
        for edit in case["edits"]:
            if edit["op"] not in NEUTRAL:
                plain = apply(plain, edit)
        _, alone = _compare(old, plain, work / "plain", toolchain, lane)
        with_twin = Counter(_finding(c.claim) for c in result.checks)
        without = Counter(_finding(c.claim) for c in alone.checks)
        if with_twin != without:
            odd = next(iter((with_twin - without) or (without - with_twin)))
            sides = ("only with twin", "only without")
            seen = sides[odd in without]
            found = (
                Failure("report", f"twin {odd[0]}", odd[1], ("both",), (seen,)),
                str(odd),
            )
    if found:
        return Judged("discrepancy", verdict, *found, measured, kinds)
    if client is None:
        return Judged("unsupported", verdict, None, _NO_CLIENT, measured, kinds)
    return Judged("agree", verdict, None, "", measured, kinds)


def _axes(case: Json) -> Axes:
    """What reduction may delete, one string per item."""
    decls = case["library"]["decls"]
    return {
        "edits": tuple(str(i) for i in range(len(case["edits"]))),
        "declarations": tuple(d["id"] for d in decls),
        "parts": tuple(f"{d['id']}.{pid}" for d in decls for pid, _ in d["parts"]),
        "bases": tuple(d["id"] for d in decls if d.get("bases")),
        "options": tuple(
            [f"flag {f}" for f in case["library"]["flags"]]
            + [f"{key} {d['id']}" for d in decls
               for key in ("attribute", "scope", "unit", "version") if d.get(key)]
        ),
    }  # fmt: skip


def restrict(case: Json, axes: Axes) -> Json:
    """The case with only the kept items."""
    kept = {key: set(items) for key, items in axes.items()}
    decls = []
    for decl in case["library"]["decls"]:
        ident = decl["id"]
        if ident not in kept["declarations"]:
            continue
        slim = {
            key: value
            for key, value in decl.items()
            if key not in ("attribute", "scope", "unit", "version")
            or not value
            or f"{key} {ident}" in kept["options"]
        }
        slim["parts"] = [p for p in decl["parts"] if f"{ident}.{p[0]}" in kept["parts"]]
        if ident not in kept["bases"]:
            slim.pop("bases", None)
        decls.append(slim)
    flags = [f for f in case["library"]["flags"] if f"flag {f}" in kept["options"]]
    return {
        **case,
        "library": {**case["library"], "decls": decls, "flags": flags},
        "edits": [e for i, e in enumerate(case["edits"]) if str(i) in kept["edits"]],
    }


def reduce_case(
    case: Json, toolchain: str, out: Path, trials: int
) -> tuple[Json, Reduction]:
    """The smallest case found with the same failure, replayed from scratch.

    A candidate counts only when it fails in the same phase, by the same rule,
    on the same entity. A build error, a crash or another finding does not.
    """

    def replay(axes: Axes, work: Path) -> Failure | None:
        candidate = restrict(case, axes)
        if not candidate["edits"] or not candidate["library"]["decls"]:
            return None
        try:
            return judge_case(candidate, work / "case", toolchain).failure
        except Exception:  # noqa: BLE001 - a crash is another failure
            return None

    result = reduce(_axes(case), replay, out, trials)
    return restrict(case, result.axes), result


def _version(command: str) -> str:
    out = subprocess.run([command, "--version"], capture_output=True, text=True)
    return out.stdout.splitlines()[0]


def artifact(
    case: Json,
    toolchain: str,
    first: Judged,
    smallest: Json,
    reduction: Reduction | None,
) -> Json:
    """All that a reviewer needs to replay one discrepancy without this run."""
    old, new = libraries(smallest)
    driver = DRIVERS[toolchain][old["lang"] == "c++"]

    def files(library: Json) -> Json:
        side: Side = render(library).side
        return {
            "header": side.header,
            "sources": [side.source, *side.more_sources],
            "version_script": side.version_script,
        }

    assert first.failure is not None
    return {
        "schema": SCHEMA,
        "campaign": CAMPAIGN,
        "seed": case["seed"],
        "index": case["index"],
        "scenario": case["scenario"],
        "original": case,
        "minimal": smallest,
        "files": {"old": files(old), "new": files(new), "client": render(old).client},
        "compiler": {
            "toolchain": toolchain,
            "driver": driver,
            "version": _version(driver),
            "flags": ["-g", "-shared", "-fPIC", *old["flags"]],
            "linker_flags": ["--version-script"] if render(old).side.version_script else [],
        },
        "target": f"{platform.machine()} {platform.system().lower()} LP64",
        "failure": asdict(first.failure),
        "first_divergent_phase": first.failure.phase,
        "detail": first.detail,
        "verdict": first.verdict,
        "measured_changes": list(first.measured),
        "reduction": (
            {
                "trials": reduction.trials,
                "single_deletion_minimal": reduction.single_deletion_minimal,
                "budget_exhausted": not reduction.single_deletion_minimal,
                "kept": reduction.axes,
            }
            if reduction
            else None
        ),
        "replay": "python -m abiforge.run.generated_edits --replay ARTIFACT",
        "requires": ["linux", driver, "readelf", "castxml"],
    }  # fmt: skip


@dataclass(frozen=True)
class Row:
    index: int
    toolchain: str
    lang: str
    scenario: str
    status: str
    verdict: str
    detail: str
    operations: tuple[str, ...]
    declarations: int
    refused: int
    differences: int
    kinds: tuple[str, ...]


def _run_case(job: tuple[int, int, tuple[str, ...], Budget, float]) -> list[Json]:
    seed, index, toolchains, budget, deadline = job
    if time.time() > deadline:
        return []
    lang = "c++" if index % 2 else "c"
    scenario = SCENARIOS[(index // 2) % len(SCENARIOS)]
    try:
        case = generate_case(seed, index, toolchains, budget)
    except (Rejected, subprocess.TimeoutExpired) as e:
        row = Row(index, "", lang, scenario, "rejected", "", str(e), (), 0, 0, 0, ())
        return [{"row": asdict(row)}]
    out = []
    for toolchain in toolchains:
        with tempfile.TemporaryDirectory() as scratch:
            try:
                judged = judge_case(case, Path(scratch), toolchain)
            except Exception as e:  # noqa: BLE001 - a crash is an outcome here
                judged = Judged("failed", detail=f"{type(e).__name__}: {e}"[:500])
        row = Row(
            index,
            toolchain,
            lang,
            scenario,
            judged.status,
            judged.verdict,
            judged.detail,
            tuple(e["op"] for e in case["edits"]),
            len(case["library"]["decls"]),
            case["refused"],
            len(judged.measured),
            judged.kinds,
        )
        item: Json = {"row": asdict(row)}
        if judged.status in ("discrepancy", "failed"):
            item |= {"case": case, "judged": judged}
        out.append(item)
    return out


def run(
    out: Path, seed: int, toolchains: tuple[str, ...], budget: Budget
) -> dict[str, Any]:
    """Run the campaign and write its receipt and artifacts under *out*."""
    out.mkdir(parents=True)
    start = time.time()
    jobs = [
        (seed, i, toolchains, budget, start + budget.seconds)
        for i in range(budget.cases)
    ]
    with ProcessPoolExecutor(budget.jobs) as pool:
        items = [item for part in pool.map(_run_case, jobs) for item in part]
    rows = [item["row"] for item in items]
    # One artifact per distinct failure. The first case that shows it stands.
    distinct: dict[tuple[str, str], Json] = {}
    for item in items:
        if item["row"]["status"] == "discrepancy":
            cause = item["judged"].failure
            distinct.setdefault((cause.rule, str(cause.expected)), item)
    saved = []
    for n, item in enumerate(distinct.values()):
        case, judged = item["case"], item["judged"]
        toolchain = item["row"]["toolchain"]
        smallest, reduction = case, None
        if n < budget.reductions:
            smallest, reduction = reduce_case(
                case, toolchain, out / f"reduce-{n}", budget.reduction_trials
            )
        path = out / f"discrepancy-{n}.json"
        data = artifact(case, toolchain, judged, smallest, reduction)
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        saved.append({"file": path.name, **data["failure"]})
    receipt = {
        "schema": SCHEMA,
        "campaign": CAMPAIGN,
        "seed": seed,
        "budget": asdict(budget),
        "toolchains": {t: _version(DRIVERS[t][0]) for t in toolchains},
        "cases_requested": budget.cases,
        "cases_run": len({row["index"] for row in rows}),
        "statuses": {s: sum(r["status"] == s for r in rows) for s in _STATUSES},
        "scenarios": dict(Counter(r["scenario"] for r in rows if r["toolchain"])),
        "operations": dict(
            Counter(o for r in rows if r["toolchain"] for o in r["operations"])
        ),
        "kinds": sorted({k for r in rows for k in r["kinds"]}),
        "refused_declarations": sum(
            r["refused"] for r in rows if r["toolchain"] in ("", *toolchains[:1])
        ),
        "with_measured_change": sum(r["differences"] > 0 for r in rows),
        "discrepancies": saved,
        "seconds": round(time.time() - start, 1),
    }
    (out / "rows.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    (out / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def replay_artifact(path: Path, work: Path) -> Judged:
    """Judge an artifact's minimal case again with the installed tools."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA or data.get("campaign") != CAMPAIGN:
        raise ValueError("not an artifact of this campaign")
    return judge_case(data["minimal"], work, data["compiler"]["toolchain"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("out", type=Path, nargs="?", help="new output directory")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--toolchain", action="append", choices=sorted(DRIVERS))
    parser.add_argument("--replay", type=Path, help="judge one saved artifact again")
    for name, value in asdict(Budget()).items():
        flag = "--" + name.replace("_", "-")
        parser.add_argument(flag, type=type(value), default=value)
    args = parser.parse_args(argv)
    if args.replay:
        with tempfile.TemporaryDirectory() as scratch:
            judged = replay_artifact(args.replay, Path(scratch))
        print(json.dumps(asdict(judged), indent=2))
        return 0 if judged.status == "agree" else 1
    if args.out is None:
        parser.error("OUT is required")
    budget = Budget(**{key: getattr(args, key) for key in asdict(Budget())})
    toolchains = tuple(args.toolchain or [t for t in DRIVERS if shutil.which(t)])
    if not toolchains:
        parser.error("no supported compiler is installed")
    receipt = run(args.out.resolve(), args.seed, toolchains, budget)
    print(json.dumps(receipt, indent=2))
    counts = receipt["statuses"]
    return 1 if counts["discrepancy"] or counts["failed"] or not counts["agree"] else 0


if __name__ == "__main__":
    sys.exit(main())
