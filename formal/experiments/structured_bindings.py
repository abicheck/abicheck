"""Verify C++26 binding spellings against frozen client outputs and source reports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.structured_bindings import STATES, State, header, observation
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .labels import build, check_pair

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"


def replay(root: Path, cc: str, *, reduced: bool) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    releases = {
        state: build(
            root / "-".join(map(str, state)),
            header(state),
            observation(state),
            standard,
            cc,
        )
        for state in STATES
    }
    run(
        [cc, f"-std={standard}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "struct Single { int x; };\n"
        "int f(Single v) { auto& [x [[maybe_unused]]] = v; return x; }\n",
    )

    canonical = {
        outcome: state for state, (_, outcome) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        schedule = [
            ((1 + a, 3 + b), (1 + c, 3 + d))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    outcomes = {(releases[a][1], releases[b][1]) for a, b in reference}
    if set(schedule) != outcomes or len(schedule) != len(outcomes):
        raise ValueError("Lean schedule differs from the ordered client outputs")
    selection = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        old, before = releases[a]
        new, after = releases[b]
        return dict(old=a, new=b, **check_pair(old, new, changed=before != after))

    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend="clang-source",
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, outcome) for state, (_, outcome) in releases.items()],
        rows=[compare(a, b) for a, b in selection],
        spelling_controls=[
            compare(canonical[outcome], state)
            for state, (_, outcome) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-bindings-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
