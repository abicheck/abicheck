"""Check loss of a defaulted three-way comparison against frozen C++ clients."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.three_way_comparison import (
    CLIENTS,
    DEFAULTED_SYMBOL,
    SYMBOLS,
    accepts,
    header,
)
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/three_way_comparison.csv"
State = tuple[bool, bool]


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
    *,
    omit_comparison: bool = False,
) -> tuple[AbiSnapshot, dict[str, bool]]:
    available, spelling = state
    root.mkdir()
    api = root / "api.hpp"
    api.write_text(header(available, spelling, omit_comparison=omit_comparison))
    library = root / "libprobe.so"
    run(
        [
            cc,
            flag,
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        root,
        '#include "api.hpp"\nint anchor() { return 42; }\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {row.split()[-1] for row in exports} != {"anchor"}:
        raise ValueError("the comparison edit changed the binary exports")
    observed = {}
    expected_errors = (
        ("no match", "invalid operands") if omit_comparison else ("deleted",)
    )
    for name, source in CLIENTS.items():
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n' + source,
            check=False,
        )
        observed[name] = result.returncode == 0
        if observed[name] != accepts(available and not omit_comparison, name):
            raise ValueError(
                f"{state} {name}: unexpected compiler result: {result.stderr}"
            )
        if result.returncode and (
            result.returncode != 1
            or not any(
                "error:" in line and any(message in line for message in expected_errors)
                for line in result.stderr.splitlines()
            )
        ):
            raise ValueError(
                f"{state} {name}: expected compiler diagnosis {expected_errors}: {result.stderr}"
            )
    return inspect(library, api, backend, [flag]), observed


def _check(
    backend: str,
    before: tuple[AbiSnapshot, dict[str, bool]],
    after: tuple[AbiSnapshot, dict[str, bool]],
) -> None:
    old, prior = before
    new, current = after
    deleted = prior["rewritten"] and not current["rewritten"]
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    if deleted:
        kind = "FUNC_DELETED"
        expected_verdict = "API_BREAK"
        exact = [(f.kind, f.symbol) for f in findings if f.symbol in SYMBOLS]
        if (
            sorted(exact) != sorted((kind, symbol) for symbol in SYMBOLS)
            or verdict != expected_verdict
        ):
            raise ValueError(
                f"{backend}: {verdict} {exact}, expected {kind} on {sorted(SYMBOLS)}"
            )
    elif verdict in {"API_BREAK", "BREAKING"} or (
        prior == current and (verdict != "NO_CHANGE" or findings)
    ):
        raise ValueError(
            f"{backend}: a preserving comparison unexpectedly found {verdict} {findings}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    states = tuple(product((False, True), repeat=2))
    releases = {
        state: build(root / f"release-{index}", cc, flag, backend, state)
        for index, state in enumerate(states)
    }
    clients = tuple(CLIENTS)
    with TABLE.open() as source:
        canonical = [
            ((bool(a), False), (bool(b), False), clients[role])
            for a, b, role in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, clients))
    selected = canonical if reduced else reference

    def observe(row: tuple[State, State, str]) -> tuple[bool, bool, bool, bool]:
        old, new, client = row
        return old[0], new[0], releases[old][1][client], releases[new][1][client]

    required = {observe(row) for row in reference}
    compact_rows = [observe(row) for row in canonical]
    if set(compact_rows) != required or len(compact_rows) != len(required):
        raise ValueError("the compiler outcomes disagree with the Lean projection")
    pairs = sorted({(old, new) for old, new, _ in selected})
    for old, new in pairs:
        _check(backend, releases[old], releases[new])
    for state in (False, True):
        _check(backend, releases[state, False], releases[state, True])
    absent, _ = build(
        root / "omitted", cc, flag, backend, (True, False), omit_comparison=True
    )
    judgement = CHECKER.judge(releases[True, False][0], absent)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [(f.kind, f.symbol) for f in findings if f.symbol in SYMBOLS]
    if verdict != "API_BREAK" or exact != [
        ("INLINE_FUNCTION_REMOVED", DEFAULTED_SYMBOL)
    ]:
        raise ValueError(
            f"{backend}: removing only P's declaration returned {verdict} {exact}"
        )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "absence_control": exact,
        "compact_rows": compact_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
