"""Verify C++20 conditional explicitness in headers and compiled clients."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections import Counter
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.conditional_explicit import (
    CLIENTS,
    EXPORTS,
    FORMS,
    GRAMMAR_HEAD,
    PROVIDER,
    USES,
    accepts,
    header,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/conditional_explicit.csv"
State = tuple[bool, bool]
Clients = dict[tuple[str, str], bool]
SYMBOLS = {
    "clang": ("_ZN3api6TargetC1Ei", "_ZNK3api6SourcecviEv"),
    "castxml": ("__abicheck_ctor__api::Target(int)", "_ZNK3api6SourcecviEv"),
}


def build(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> tuple[AbiSnapshot, Clients]:
    explicit, literal = state
    root.mkdir()
    api = root / "api.hpp"
    api.write_text(header(explicit, literal))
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
        '#include "api.hpp"\n' + PROVIDER,
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {row.split()[-1] for row in exports} != EXPORTS:
        raise ValueError(f"{state}: conditional explicitness changed the ELF exports")

    observed = {}
    for (form, client), statement in USES.items():
        source = (
            '#include "api.hpp"\n'
            "void control() { int value = api::Control{}; (void)value; }\n"
            f"void use() {{ {statement} }}\n"
        )
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            source,
            check=False,
        )
        observed[form, client] = result.returncode == 0
        if observed[form, client] != accepts(explicit, client):
            raise ValueError(
                f"{form} {client} {state}: unexpected compilation result: {result.stderr}"
            )
        if result.returncode and (
            result.returncode != 1 or "conver" not in result.stderr
        ):
            raise ValueError(
                f"{form} {client} {state}: no conversion diagnostic: {result.stderr}"
            )
    return inspect(library, api, backend, [flag]), observed


def _check(
    backend: str,
    before: tuple[AbiSnapshot, Clients],
    after: tuple[AbiSnapshot, Clients],
) -> None:
    old, old_clients = before
    new, new_clients = after
    expected = Counter()
    expected_verdict = "NO_CHANGE"
    for form, symbol in zip(FORMS, SYMBOLS[backend], strict=True):
        prior, current = old_clients[form, "implicit"], new_clients[form, "implicit"]
        if prior and not current:
            expected["CTOR_EXPLICIT_ADDED", symbol, "implicit", "explicit"] += 1
            expected_verdict = "API_BREAK"
        elif current and not prior:
            expected["CTOR_EXPLICIT_REMOVED", symbol, "explicit", "implicit"] += 1
            if expected_verdict != "API_BREAK":
                expected_verdict = "COMPATIBLE_WITH_RISK"
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    actual = Counter((f.kind, f.symbol, f.old_value, f.new_value) for f in findings)
    if actual != expected or verdict != expected_verdict:
        raise ValueError(
            f"{backend}: {verdict} {actual}, expected {expected_verdict} {expected}"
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
        state: build(root / f"release-{i}", cc, flag, backend, state)
        for i, state in enumerate(states)
    }
    with TABLE.open() as source:
        canonical = [
            (FORMS[form], (bool(old), False), (bool(new), False), CLIENTS[client])
            for form, old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(FORMS, states, states, CLIENTS))
    selected = canonical if reduced else reference

    def observe(
        rows: list[tuple[str, State, State, str]],
    ) -> list[tuple[str, bool, bool, bool, bool]]:
        return [
            (
                form,
                old[0],
                new[0],
                releases[old][1][form, client],
                releases[new][1][form, client],
            )
            for form, old, new, client in rows
        ]

    projection = set(observe(reference))
    compact = observe(canonical)
    if set(compact) != projection or len(compact) != len(projection):
        raise ValueError("the compiler observations disagree with the Lean schedule")
    pairs = {(old, new) for _, old, new, _ in selected}
    for old, new in sorted(pairs):
        _check(backend, releases[old], releases[new])
    for state in (False, True):
        _check(backend, releases[state, False], releases[state, True])
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "grammar_head": GRAMMAR_HEAD,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": compact,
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
