# SPDX-License-Identifier: Apache-2.0
"""Name the first phase in which a measured ABI fact is lost or changed.

``python -m abiforge.run.phase_campaign OUT`` measures each fixture pair with
the independent observers, then holds every abicheck phase to those numbers:

``extraction``     the snapshot states the measured value of each shared fact
``serialization``  the same facts survive a trip through a stored snapshot file
``detection``      raw findings are true and cover every measured change
``policy``         no finding vanishes, each decision follows from its facts
``gate``           verdict and exit code match the strongest decision
``json``/``sarif`` each rendering states the classified findings, no others
``cli``            the ``abicheck compare`` process says the same

The expected side is never abicheck's output from an earlier phase, except in
the pure projections (json, sarif, cli), which must repeat what was classified.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from abiforge.checkers.claim_phases import (
    EXIT_CODES,
    SNAPSHOT_ASPECTS,
    Phases,
    run_cli,
    run_phases,
)
from abiforge.model.claim_fixtures import Pair, pairs
from abiforge.model.claim_rules import CLAIM_RULES
from abiforge.model.claim_verifier import verify
from abiforge.model.claims import Claim, Evidence, Key, Value, Verification
from abiforge.run.claim_campaign import DRIVERS, build
from abiforge.run.claim_observers import Observed, observe

PHASES = (
    "observation",
    "extraction",
    "serialization",
    "detection",
    "policy",
    "gate",
    "json",
    "sarif",
    "cli",
)


#: A comparison's verdict is its strongest decision.
_SEVERITY = (
    "NO_CHANGE",
    "COMPATIBLE",
    "COMPATIBLE_WITH_RISK",
    "API_BREAK",
    "BREAKING",
)


@dataclass(frozen=True)
class Divergence:
    phase: str
    detail: str


def _measured(side: Observed) -> dict[Key, Value]:
    """The observers' facts in the snapshot's terms, public entities only."""
    out: dict[Key, Value] = {}
    for evidence in side.evidence:
        for key, value in evidence.facts.items():
            named = key.entity in (
                side.declared if key.aspect.startswith("function.") else side.public
            )
            if named or key.aspect.startswith("symbol."):
                out[key] = value
                if key.aspect == "function.params" and isinstance(value, tuple):
                    out[Key(key.entity, "function.arity")] = len(value)
    return out


def _compare_facts(measured: dict[Key, Value], stated: dict[Key, Value]) -> str | None:
    """The first shared fact the two disagree on, or that one side lacks."""
    entities = {(k.entity, k.aspect) for k in measured}
    for key in sorted(measured):
        if key.aspect not in SNAPSHOT_ASPECTS:
            continue
        if key not in stated:
            return f"{key} = {measured[key]} is missing"
        if stated[key] != measured[key]:
            return f"{key} is {measured[key]}, stated as {stated[key]}"
    for key in sorted(stated):
        if (key.entity, key.aspect) in entities and key not in measured:
            return f"{key} = {stated[key]} was never measured"
    return None


def _projection(expected: Iterable[Claim], actual: Iterable[Claim]) -> str | None:
    """Two renderings of one finding list, compared as multisets."""
    left, right = (
        Counter(replace(c, claim_id="") for c in claims)
        for claims in (expected, actual)
    )
    if lost := left - right:
        return f"lost {next(iter(lost))}"
    if extra := right - left:
        return f"invented {next(iter(extra))}"
    return None


def _unslotted(claims: Iterable[Claim]) -> list[Claim]:
    """SARIF has no member or position field, so it is held to the rest."""
    return [replace(c, slot="") for c in claims]


def _answer(result: Verification, decided: bool) -> str | None:
    for check in result.checks:
        wrong = check.status in ("contradicted", "conflicting_evidence")
        if not decided and check.reason == "duplicate claim":
            # Header and DWARF detectors each state a change. Policy merges them.
            continue
        # A raw finding has no decision yet. Everything else must hold.
        undecided = check.reason == "report states no decision"
        if wrong or (undecided and decided):
            return f"{check.claim.kind} {check.claim.entity}: {check.reason}"
    if result.omissions:
        o = result.omissions[0]
        return f"no finding for {o.key}: {o.old} -> {o.new}"
    if result.conflicts:
        return f"observers disagree on {result.conflicts[0]}"
    return None


def first_divergence(old: Observed, new: Observed, phases: Phases) -> Divergence | None:
    """The earliest phase that departs from the measurements."""
    evidence: tuple[Evidence, ...] = (*old.evidence, *new.evidence)
    public = old.public | new.public
    measured = (_measured(old), _measured(new))

    def observation() -> str | None:
        if not all(measured):
            return "nothing measured"
        if gaps := (*old.gaps, *new.gaps):
            return f"not measured: {gaps[0]}"
        return _answer(
            replace(verify(evidence, (), public=public), omissions=()), decided=False
        )

    def extraction() -> str | None:
        return _compare_facts(measured[0], phases.extracted[0]) or _compare_facts(
            measured[1], phases.extracted[1]
        )

    def serialization() -> str | None:
        for before, after in zip(phases.extracted, phases.restored, strict=True):
            if before != after:
                key = min(
                    k
                    for k in before.keys() | after.keys()
                    if before.get(k) != after.get(k)
                )
                return f"{key}: {before.get(key)} became {after.get(key)}"
        return None

    def detection() -> str | None:
        return _answer(verify(evidence, phases.detected, public=public), decided=False)

    def policy() -> str | None:
        raw = Counter((c.kind, c.entity) for c in phases.detected)
        for finding in raw:
            if finding not in phases.recorded:
                return f"{finding} left no disposition record"
        return _answer(verify(evidence, phases.classified, public=public), decided=True)

    def gate() -> str | None:
        wanted = max(
            (EXIT_CODES.get(c.decision or "", 0) for c in phases.classified), default=0
        )
        if phases.exit_code != wanted:
            return f"exit code {phases.exit_code}, decisions ask for {wanted}"
        # Several verdicts exit with 0, so the code does not settle the verdict.
        verdict = max(
            (
                *phases.folded,
                *(
                    c.decision or "NO_CHANGE"
                    for c in phases.classified
                    # A kind with a rule states a change, whatever the report says.
                    if c.kind in CLAIM_RULES
                    or (c.kind, c.entity) not in phases.standing
                ),
            ),
            key=_SEVERITY.index,
            default="NO_CHANGE",
        )
        if phases.verdict != verdict:
            return f"verdict {phases.verdict}, decisions ask for {verdict}"
        return None

    steps: tuple[tuple[str, Callable[[], str | None]], ...] = (
        ("observation", observation),
        ("extraction", extraction),
        ("serialization", serialization),
        ("detection", detection),
        ("policy", policy),
        ("gate", gate),
        ("json", lambda: _projection(phases.classified, phases.json)),
        (
            "sarif",
            lambda: _projection(
                _unslotted(phases.classified), _unslotted(phases.sarif)
            ),
        ),
    )
    for name, step in steps:
        if detail := step():
            return Divergence(name, detail)
    return None


def command_divergence(
    phases: Phases,
    code: int,
    verdict: str,
    reported: Iterable[Claim],
    sarif: Iterable[Claim],
) -> Divergence | None:
    """What the command says otherwise than the typed run did."""
    detail = _projection(phases.json, reported) or _projection(phases.sarif, sarif)
    if not detail and verdict != phases.verdict:
        detail = f"verdict {verdict}, expected {phases.verdict}"
    if not detail and code != phases.exit_code:
        detail = f"exit code {code}, expected {phases.exit_code}"
    return Divergence("cli", detail) if detail else None


@dataclass(frozen=True)
class PhaseOutcome:
    pair: str
    family: str
    toolchain: str
    phases: int
    kinds: tuple[str, ...]
    divergence: Divergence | None


def _run_pair(job: tuple[Pair, str, Path, bool]) -> PhaseOutcome:
    pair, toolchain, root, cli = job
    work = root / toolchain / pair.name
    sides = [
        build(pair, side, work / name, toolchain)
        for name, side in (("old", pair.old), ("new", pair.new))
    ]
    old = observe(sides[0], "old", work / "observe-old")
    new = observe(sides[1], "new", work / "observe-new")
    operands = [(s.library, [s.header]) for s in sides]
    phases = run_phases(operands[0], operands[1], work)
    found = first_divergence(old, new, phases)
    commanded = found is None and cli
    if commanded:
        found = command_divergence(phases, *run_cli(operands[0], operands[1], work))
    kinds = {c.kind for c in phases.detected} | {c.kind for c in phases.classified}
    return PhaseOutcome(
        pair.name,
        pair.family,
        toolchain,
        len(PHASES) - (not commanded),
        tuple(sorted(kinds)),
        found,
    )


def run(
    root: Path,
    toolchains: Iterable[str],
    selected: Iterable[Pair] | None = None,
    jobs: int = 4,
    cli: frozenset[str] = frozenset(),
) -> tuple[PhaseOutcome, ...]:
    chosen = tuple(pairs() if selected is None else selected)
    work = [(p, t, root, p.name in cli) for t in toolchains for p in chosen]
    with ProcessPoolExecutor(jobs) as pool:
        return tuple(pool.map(_run_pair, work))


#: One pair per family plus a control: what the process-level phase covers.
CLI_PAIRS = frozenset(
    {
        "record_insert",
        "enum_value",
        "symbol_remove",
        "param_drop",
        "base_virtual",
        "base_virtual_same",
    }
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("out", type=Path, help="new directory for builds and receipt")
    parser.add_argument("--toolchain", action="append", choices=sorted(DRIVERS))
    parser.add_argument("--pair", action="append", help="only this pair")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    selected = [p for p in pairs() if not args.pair or p.name in args.pair]
    if args.pair and len(selected) != len(set(args.pair)):
        parser.error("unknown --pair")
    args.out.mkdir(parents=True)
    root = args.out.resolve()
    start = time.monotonic()
    outcomes = run(
        root,
        args.toolchain or [t for t in DRIVERS if shutil.which(t)],
        selected,
        args.jobs,
        CLI_PAIRS,
    )
    failed = [o for o in outcomes if o.divergence]
    receipt = {
        "schema": 1,
        "comparisons": len(outcomes),
        "phases": list(PHASES),
        "cli_comparisons": sum(o.phases == len(PHASES) for o in outcomes),
        "kinds": sorted({k for o in outcomes for k in o.kinds}),
        "divergences": [
            {
                "pair": o.pair,
                "toolchain": o.toolchain,
                "first_divergent_phase": o.divergence.phase,
                "detail": o.divergence.detail,
            }
            for o in failed
            if o.divergence
        ],
    }
    (root / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    for o in failed:
        assert o.divergence is not None
        print(
            f"FAIL {o.toolchain}/{o.pair}: {o.divergence.phase}: {o.divergence.detail}"
        )
    print(
        f"{len(outcomes) - len(failed)}/{len(outcomes)} comparisons hold in every"
        f" phase, {time.monotonic() - start:.0f} s"
    )
    return 0 if outcomes and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
