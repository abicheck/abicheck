"""Verify named Unicode escape witnesses with compiler clients and header snapshots."""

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
from abiforge.model.named_unicode import CHARS, FORMS, HEADS, SPELLINGS, client, header
from abiforge.run.lambda_deduced_object import compile_clients
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.model.named_unicode import State

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/named_unicode.csv"
MARKER = ("CONSTANT_CHANGED", "api::marker")
TARGET = ("TEMPLATE_PARAM_DEFAULT_CHANGED", "api::Choice")


def build(
    root: Path, state: State, compiler: str, flag: str, backend: str
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    api, library = build_release(root, compiler, flag, header(state))
    snapshot = inspect(library, api, backend, [flag])
    meaning = state[0]
    defaults = snapshot.cxx_template_defaults or {}
    if defaults.get("class api::Choice") != (f"api::{CHARS[meaning // 2]}",):
        raise ValueError(
            f"{backend} {state}: unavailable or incorrect default {defaults}"
        )
    observed = compile_clients(
        root,
        compiler,
        flag,
        '#include "api.hpp"\n',
        tuple(client(i) for i in range(FORMS)),
        tuple(i == meaning for i in range(FORMS)),
    )
    return snapshot, observed


def _edition_control(root: Path, compiler: str) -> None:
    program = [
        compiler,
        "-std=c++20",
        "-pedantic-errors",
        "-fsyntax-only",
        "-x",
        "c++",
        "-",
    ]
    baseline = run(program, root, header((0, "numeric", "numeric")), check=False)
    named = run(program, root, header((0, "named", "named")), check=False)
    if baseline.returncode != 0 or named.returncode != 1:
        raise ValueError(
            f"{compiler}: unexpected C++20 controls {baseline.stderr} {named.stderr}"
        )


def _expected(old: int, new: int) -> set[tuple[str, str]]:
    findings = set()
    if old % 2 != new % 2:
        findings.add(MARKER)
    if old // 2 != new // 2:
        findings.add(TARGET)
    return findings


def replay(
    root: Path, compiler: str, backend: str, edition: str, *, reduced: bool
) -> dict[str, object]:
    std = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if std is None:
        raise ValueError(f"{compiler} cannot select {edition}")
    _edition_control(root, compiler)
    states = tuple(product(range(FORMS), SPELLINGS, SPELLINGS))
    releases = {
        state: build(root / str(i), state, compiler, f"-std={std}", backend)
        for i, state in enumerate(states)
    }
    with TABLE.open() as source:
        rows = [tuple(map(int, row)) for row in csv.reader(source)]
    canonical = [
        ((a, "named", "named"), (b, "named", "named"), client_id)
        for a, b, client_id, _, _ in rows
    ]
    reference = list(product(states, states, range(FORMS)))

    def observe(row: tuple[State, State, int]) -> tuple[int, int, bool, bool]:
        old, new, index = row
        return old[0], new[0], releases[old][1][index], releases[new][1][index]

    projection = [observe(row) for row in canonical]
    if projection != [(a, b, bool(x), bool(y)) for a, b, _, x, y in rows]:
        raise ValueError("compiler outcomes differ from the exported Lean rows")
    if len(projection) != len(set(projection)) or set(projection) != {
        observe(row) for row in reference
    }:
        raise ValueError("compiler outcomes differ from the Lean projection")
    selected = canonical if reduced else reference
    pairs = {(old, new) for old, new, _ in selected}
    # Check all spelling combinations even in the compact schedule.
    spelling_controls = {(state, (state[0], "named", "named")) for state in states}
    for old, new in sorted(pairs | spelling_controls):
        judgement = CHECKER.judge(releases[old][0], releases[new][0])
        verdict, findings = judgement.verdict, judgement.findings
        expected = _expected(old[0], new[0])
        actual = {(f.kind, f.symbol) for f in findings}
        if actual != expected or (not expected and verdict != "NO_CHANGE"):
            raise ValueError((backend, old, new, actual, expected, verdict))
    return {
        "compiler": run([compiler, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projection,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        result = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
