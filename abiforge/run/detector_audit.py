# SPDX-License-Identifier: Apache-2.0
"""D1: challenge the two Lean address witnesses against a full checker replay.

Faults are injected into measured seam outputs in memory. This measures
sensitivity of assertions to corrupted evidence, not source mutation coverage.
The ledger of historical bugs remains separate from these synthetic challenges.
"""

from __future__ import annotations

import argparse
import itertools
import json
import platform
import subprocess
import tempfile
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import snapshot
from abiforge.checkers.array_address import address_assertion
from abiforge.checkers.detector_audit import AddressFacts, acquired, compare
from abiforge.checkers.protocol import Judgement
from abiforge.model.array_address import ADDRESS, State, address_witnesses
from abiforge.model.exact import FindingAssertion, Outcome
from abiforge.model.finding import Finding
from abiforge.model.linux_coverage_map import LAYOUT_AXES
from abiforge.run.linux_map_layout import generate

FAULTS = {
    "missing-offset": "acquisition",
    "drop-member": "raw",
    "swap-direction": "raw",
    "omit-size": "raw",
    "multi-edit-mask": "raw",
    "policy-downgrade": "policy",
}


def _acquisition(state: State, facts: AddressFacts) -> Outcome:
    if None in (facts.size_bits, facts.tag_bits, facts.sibling_bits):
        return Outcome("inconclusive", why="missing size or member offset")
    _, moved, stride = state
    if facts != AddressFacts(8 * stride, 8 * int(moved), 8 * int(not moved)):
        return Outcome("fail", ("acquired layout differs from compiled fixture",))
    return Outcome("pass")


def _policy(assertion: FindingAssertion, result: Judgement, identity: bool) -> Outcome:
    exact = assertion.judge(result.findings)
    if exact.status != "pass":
        return exact
    if result.verdict != ("NO_CHANGE" if identity else "BREAKING"):
        return Outcome("fail", ("unexpected verdict",))
    if any(
        f.impact != "BREAKING" for f in result.findings if assertion.scope.covers(f)
    ):
        return Outcome("fail", ("wrong impact on layout finding",))
    return exact


def challenge(
    old: State,
    new: State,
    after: AddressFacts,
    raw: tuple[Finding, ...],
    policy: Judgement,
) -> set[str]:
    """Run only after both snapshots and both sets of findings matched."""
    assertion = address_assertion(old, new)
    offset = "TYPE_FIELD_OFFSET_CHANGED"
    mutations = {
        "drop-member": tuple(f for f in raw if f.field_name != "tag"),
        "swap-direction": tuple(
            replace(f, old_value=f.new_value, new_value=f.old_value) for f in raw
        ),
        "omit-size": tuple(f for f in raw if f.kind != "TYPE_SIZE_CHANGED"),
        "multi-edit-mask": tuple(
            f for f in raw if f.kind != offset or old[0] == new[0]
        ),
    }
    detected = {
        name
        for name, findings in mutations.items()
        if assertion.judge(findings).status == "fail"
    }
    # A missing fact invalidates even an identity control. Never count the
    # resulting unknown as evidence of a detector failure.
    if _acquisition(new, replace(after, tag_bits=None)).status == "inconclusive":
        detected.add("missing-offset")
    downgraded = replace(
        policy,
        findings=tuple(
            replace(f, impact="COMPATIBLE") if assertion.scope.covers(f) else f
            for f in policy.findings
        ),
    )
    if _policy(assertion, downgraded, old == new).status == "fail":
        detected.add("policy-downgrade")
    return detected


def _stress_control(
    root: Path, compiler: str, backend: str, std: str
) -> dict[str, Any]:
    """A separate LP64 counterexample outside the 12-state unsigned/signed grid."""
    snaps = []
    cxx = std == "c++17"
    for side, alias, qualifier, count in (
        ("old", "unsigned", "", 1),
        ("new", "signed", "const ", 8193),
    ):
        header = root / f"{side}.h"
        header.write_text(
            f"typedef {alias} char Byte;\n"
            f"struct Row {{ Byte tag; {qualifier}int *ref; unsigned char tail[{count}]; }};\n"
            "extern struct Row rows[7];\n"
        )
        library = root / f"{side}.so"
        subprocess.run(
            [
                compiler,
                "-shared",
                "-fPIC",
                "-s",
                f"-std={std}",
                "-x",
                "c++" if cxx else "c",
                "-",
                "-o",
                library,
            ],
            input=f'#include "{header.name}"\n'
            + ("static_assert" if cxx else "_Static_assert")
            + f'(sizeof(struct Row) == {count + 23}, "size");\n'
            + "struct Row rows[7];\n",
            cwd=root,
            text=True,
            check=True,
        )
        snaps.append(
            snapshot(
                library,
                [header],
                version="1",
                is_cxx=cxx,
                backend=backend,
                gcc_options=f"-std={std}",
            )
        )
    raw, result = compare(*snaps)
    expected = {
        "truncate-size-16": ("TYPE_SIZE_CHANGED", "Row", "192", "65728"),
        "stale-alias": ("TYPEDEF_BASE_CHANGED", "Byte", "unsigned char", "signed char"),
        "lost-qualifier": (
            "FIELD_POINTEE_QUALIFIER_CHANGED",
            "Row",
            "int*",
            "const int*",
        ),
    }

    def matches(findings: tuple[Finding, ...], name: str) -> bool:
        kind, entity, before, after = expected[name]
        values = [
            (
                (f.old_value or "").replace(" *", "*"),
                (f.new_value or "").replace(" *", "*"),
            )
            for f in findings
            if f.kind == kind and f.symbol == entity
        ]
        return values == [(before, after)]

    controls = {}
    for name, (kind, entity, _, new_value) in expected.items():
        matched = matches(result.findings, name) and (
            name != "truncate-size-16" or matches(raw, name)
        )
        changed = tuple(
            f
            if (f.kind, f.symbol) != (kind, entity)
            else replace(
                f,
                new_value=(
                    str(int(new_value) % 65536)
                    if name == "truncate-size-16"
                    else f.old_value
                ),
            )
            for f in result.findings
        )
        controls[name] = {
            "expected": expected[name],
            "matched": matched,
            "corruption_rejected": matched and not matches(changed, name),
        }
    return controls


def campaign(
    root: Path, compiler: str = "gcc", backend: str = "castxml", std: str = "c17"
) -> dict[str, Any]:
    """Replay all transitions, keeping unknowns and missing coverage explicit."""
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires Linux x86-64")
    if std not in ("c17", "c++17"):
        raise ValueError("requires c17 or c++17")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    selected = set(address_witnesses())
    states = list(itertools.product(*LAYOUT_AXES.values()))
    snaps = {s: generate(root, compiler, s, backend, std)[1] for s in states}
    facts = {s: acquired(snap) for s, snap in snaps.items()}
    checks = {s: _acquisition(s, facts[s]) for s in states}
    matrix: dict[str, dict[str, Any]] = {
        name: {"stage": stage, "detected_by": [], "selected_hits": []}
        for name, stage in FAULTS.items()
    }
    trials = []
    counts: Counter[str] = Counter()
    for old, new in itertools.product(states, repeat=2):
        chosen = (old, new) in selected
        trial: dict[str, Any] = {"old": old, "new": new, "selected": chosen}
        if checks[old].status != "pass" or checks[new].status != "pass":
            status = (
                "failed"
                if "fail" in (checks[old].status, checks[new].status)
                else "unknown"
            )
        else:
            raw, policy = compare(snaps[old], snaps[new])
            assertion = address_assertion(old, new)
            before = assertion.judge(raw)
            after = _policy(assertion, policy, old == new)
            trial.update(
                raw=asdict(before), policy=asdict(after), verdict=policy.verdict
            )
            status = "passed" if before.status == after.status == "pass" else "failed"
            if status == "passed":
                for fault in challenge(old, new, facts[new], raw, policy):
                    matrix[fault]["detected_by"].append(len(trials))
                    if chosen:
                        matrix[fault]["selected_hits"].append(len(trials))
        counts[status] += 1
        trials.append({**trial, "status": status})
    return {
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "target": subprocess.check_output(
            [compiler, "-dumpmachine"], text=True
        ).strip(),
        "standard": std,
        "backend": backend,
        "operation": ADDRESS.operation,
        "baseline": {
            "planned": len(trials),
            "selected": len(selected),
            **{k: counts[k] for k in ("passed", "failed", "unknown")},
        },
        "acquisition": [
            {"state": s, "facts": asdict(facts[s]), "check": asdict(checks[s])}
            for s in states
        ],
        "trials": trials,
        "fault_matrix": matrix,
        # A failed or unobserved baseline cannot establish retention or loss.
        "lost_faults": (
            [
                k
                for k, v in matrix.items()
                if v["detected_by"] and not v["selected_hits"]
            ]
            if counts["passed"] == len(trials)
            else None
        ),
        "historical": {
            "tests.verdict_only_gate_hides_missing_calibration_kind": "not replayed"
        },
        "controls": _stress_control(root, compiler, backend, std),
        "checker_transfer": "unproved",
    }


def baseline_passed(report: dict[str, Any]) -> bool:
    """Only a complete, measured replay supports a fault retention comparison."""
    return (
        report["baseline"]["passed"] == report["baseline"]["planned"] == 144
        and len(report["trials"]) == 144
        and all(t["status"] == "passed" for t in report["trials"])
        and set(report["controls"])
        == {"truncate-size-16", "stale-alias", "lost-qualifier"}
        and all(
            c["matched"] and c["corruption_rejected"]
            for c in report["controls"].values()
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=("c17", "c++17"), default="c17")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = campaign(Path(tmp), args.cc, args.backend, args.std)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(not baseline_passed(report))


if __name__ == "__main__":
    raise SystemExit(main())
