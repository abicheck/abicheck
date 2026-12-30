# SPDX-License-Identifier: Apache-2.0
"""Verify the 38 contextual classes from fresh native fixture builds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES, Clause
from tests._sysv_contextual_facts import CONTROLS, expected_outcomes, traces


def _lean_clause(clause: Clause, names: list[str]) -> str:
    return (
        "["
        + ", ".join(
            f"({names.index(name)}, {str(value).lower()})" for name, value in clause
        )
        + "]"
    )


def _lean_facts(facts: dict[str, bool], names: list[str]) -> str:
    return (
        "["
        + ", ".join(
            f"some {str(facts[key]).lower()}" if key in facts else "none"
            for key in names
        )
        + "]"
    )


def lean_checks() -> str:
    """Export kernel-checked obligations from the run-time verdict rules."""
    lines = ["import AbiLean.SysvContextual", "open AbiLean.SysvContextual", ""]
    observed = traces()
    if set(CONTEXT_RULES) != set(CONTROLS) or set(CONTEXT_RULES) != set(observed):
        raise ValueError("contextual rules and controls cover different classes")
    for index, (name, rule) in enumerate(CONTEXT_RULES.items()):
        names = sorted(rule.facts)
        breaking = "[" + ", ".join(_lean_clause(c, names) for c in rule.breaking) + "]"
        compatible = (
            "[" + ", ".join(_lean_clause(c, names) for c in rule.compatible) + "]"
        )
        lines.extend(
            (
                f"-- {name}",
                f"def breaks{index} : List Clause := {breaking}",
                f"def safe{index} : List Clause := {compatible}",
                f"example : conflictFree breaks{index} safe{index} {len(names)} = true := by decide",
                f"example : verdict breaks{index} safe{index} (List.replicate {len(names)} none) = .unknown := by decide",
            )
        )
        fixed, controls = CONTROLS[name]
        expected = expected_outcomes(observed[name])
        if set(controls) != set(expected) or set(expected.values()) != {False, True}:
            raise ValueError(
                f"{name}: the native contexts do not distinguish both outcomes"
            )
        for label, facts in controls.items():
            assignment = _lean_facts(fixed | facts, names)
            outcome = "breaking" if expected[label] else "compatible"
            lines.append(
                f"example : verdict breaks{index} safe{index} {assignment} = .{outcome} := by decide"
            )
        lines.append("")
    return "\n".join(lines)


def replay(roots: list[Path], directory: Path, *, suite: str) -> dict:
    from tests._sysv_contextual_controls import Builds
    from tests._sysv_contextual_lifetime import lifetime
    from tests._sysv_contextual_loader import guards

    observed = traces()
    builds = Builds(roots)
    workers = {"guards": guards, "lifetime": lifetime}
    builders = workers.values() if suite == "all" else (workers[suite],)
    rows = {}
    for builder in builders:
        for case in builder(builds, directory):
            if case.name in rows:
                raise ValueError(f"duplicate contextual class {case.name}")
            expected = {
                label: not breaks
                for label, breaks in expected_outcomes(observed[case.name]).items()
            }
            rows[case.name] = case.verify(expected)
            fixed, contexts = CONTROLS[case.name]
            for label, control in rows[case.name]["controls"].items():
                facts = fixed | contexts[label]
                result, missing = CONTEXT_RULES[case.name].evaluate(facts)
                if missing or result != (
                    "compatible" if control["compatible"] else "breaking"
                ):
                    raise ValueError(
                        f"{case.name}/{label}: checker and native control disagree"
                    )
                control["facts"] = facts
            print(f"{case.name}: {len(expected)} native controls", flush=True)
    if suite == "all" and set(rows) != set(CONTEXT_RULES):
        raise ValueError(
            f"missing contextual classes: {set(CONTEXT_RULES) - rows.keys()}"
        )
    return {
        "classes": len(rows),
        "automatic_classes": sorted(
            name
            for name, row in rows.items()
            if set(row["automatic_outcomes"].values()) - {"unknown"}
        ),
        "results": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", type=Path)
    parser.add_argument("--root", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--suite", choices=("all", "guards", "lifetime"), default="all")
    args = parser.parse_args()
    if args.lean is not None:
        args.lean.write_text(lean_checks(), encoding="utf-8")
    else:
        if not args.root or args.output is None:
            parser.error("native replay requires --root and --output")
        output = args.output.resolve()
        with TemporaryDirectory(dir=output.parent, prefix="sysv-contextual-") as probes:
            result = replay(args.root, Path(probes), suite=args.suite)
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
