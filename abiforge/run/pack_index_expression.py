"""Replay C++26 integer pack-index expressions against real header snapshots."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import (
    EDITION,
    EXPRESSION_GRAMMAR_HEAD,
    EXPRESSION_VALUES,
    expression_header,
)
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/pack_index_expression.csv"
)


def build(
    root: Path, cc: str, flag: str, backend: str, index: int, spelling: int
) -> AbiSnapshot:
    root.mkdir()
    api = root / "api.hpp"
    library = root / "libprobe.so"
    api.write_text(expression_header(index, spelling))
    assertions = "\n".join(
        f"static_assert(fixture::{name} == {values[index]});"
        for name, values in EXPRESSION_VALUES.items()
    )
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
        '#include "api.hpp"\n'
        + assertions
        + "\nstatic_assert(control::distinct == 8);"
        + "\nstatic_assert(control::prefixed == 7);\nint anchor() { return 0; }\n",
    )
    exported = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exported} != {"anchor"}:
        raise ValueError(f"unexpected exports in {library}")
    snap = inspect(library, api, backend, [flag], compiler=cc)
    expected = {
        f"fixture::{name}": str(values[index])
        for name, values in EXPRESSION_VALUES.items()
    }
    if snap.pack_index_constant_values != expected:
        raise ValueError(
            f"{backend}: expected {expected}, got {snap.pack_index_constant_values}"
        )
    return snap


def replay(
    root: Path, cc: str, backend: str, *, reduced: bool = False
) -> dict[str, Any]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    states = tuple(product(range(2), repeat=2))
    releases = {
        state: build(root / f"{state[0]}-{state[1]}", cc, flag, backend, *state)
        for state in states
    }
    packs = tuple(EXPRESSION_VALUES)
    with TABLE.open() as source:
        certificate = [
            (packs[int(pack)], int(old), int(new))
            for pack, old, new in csv.reader(source)
        ]
    retained = {(pack, (old, 0), (new, 0)) for pack, old, new in certificate}
    scheduled = retained if reduced else set(product(packs, states, states))
    comparisons = {
        (old, new): answer(releases[old], releases[new])["findings"]
        for old, new in {(old, new) for _, old, new in scheduled}
    }
    observed = {}
    for pack, old, new in sorted(scheduled):
        values = EXPRESSION_VALUES[pack]
        findings = {
            symbol
            for kind, symbol in comparisons[old, new]
            if kind == "CONSTANT_CHANGED"
        }
        expect = {"fixture::distinct"} if old[0] != new[0] else set()
        if findings != expect:
            raise ValueError(
                f"{backend} {old} to {new}: unexpected constants {findings}"
            )
        observed[pack, old, new] = (
            values[old[0]],
            values[new[0]],
            f"fixture::{pack}" in findings,
        )
    compact = [observed[pack, (old, 0), (new, 0)] for pack, old, new in certificate]
    required = {
        (a, b, a != b)
        for values in EXPRESSION_VALUES.values()
        for a, b in product(values, repeat=2)
    }
    if (
        set(compact) != required
        or set(observed.values()) != required
        or len(compact) != len(required)
    ):
        raise ValueError(
            "the compiler and checker observations differ from the Lean schedule"
        )
    return {
        "grammar": EXPRESSION_GRAMMAR_HEAD,
        "standard": EDITION,
        "standard_flag": flag,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(packs) * len(states) ** 2,
        "executed_scenarios": len(observed),
        "compact_rows": compact,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(Path(work), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
