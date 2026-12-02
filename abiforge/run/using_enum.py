"""Replay C++20 namespace-scope using-enum lookup across header releases."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.using_enum import CONTROLS, MEMBERS, STATES, accepts, header
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/using_enum.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build_release(
    root: Path, cc: str, flag: str, declaration: str, checks: str
) -> tuple[Path, Path]:
    root.mkdir()
    api = root / "api.hpp"
    library = root / "libprobe.so"
    api.write_text(declaration)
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
        '#include "api.hpp"\n' + checks + "int anchor() { return 0; }\n",
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != {"anchor"}:
        raise ValueError("using enum changed the ELF exports")
    return api, library


def build(
    root: Path, cc: str, flag: str, backend: str, state: str
) -> tuple[AbiSnapshot, dict[str, bool]]:
    checks = (
        "static_assert(static_cast<int>(api::status::busy) == 11);\n"
        "static_assert(static_cast<int>(control::ready) == 42);\n"
    )
    api, library = build_release(root, cc, flag, header(state), checks)

    observed = {}
    for member, value in MEMBERS.items():
        client = (
            '#include "api.hpp"\n'
            f"static_assert(static_cast<int>(api::{member}) == {value});\n"
        )
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            client,
            check=False,
        )
        observed[member] = result.returncode == 0
        if observed[member] != accepts(state, member):
            raise ValueError(
                f"{state} {member}: unexpected lookup result {result.stderr}"
            )
        missing = (
            f"no member named '{member}' in namespace 'api'",
            f"'{member}' is not a member of 'api'",
        )
        if result.returncode and (
            result.returncode != 1 or not any(text in result.stderr for text in missing)
        ):
            raise ValueError(
                f"{state} {member}: compiler failed without a lookup diagnostic"
            )
    return inspect(library, api, backend, [flag]), observed


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    actual_flag = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if actual_flag is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={actual_flag}"
    releases = {
        state: build(root / state, cc, flag, backend, state)
        for state in (*STATES, *CONTROLS)
    }
    with TABLE.open() as source:
        compact = [
            (STATES[a], STATES[b], tuple(MEMBERS)[m])
            for a, b, m in (map(int, row) for row in csv.reader(source))
        ]
    all_rows = tuple(product(STATES, STATES, MEMBERS))
    selected = compact if reduced else all_rows
    # Verify every release pair's exact findings independently of which
    # clients the Lean acceptance schedule retains.
    for prior, current in product(STATES, repeat=2):
        before, old_clients = releases[prior]
        after, new_clients = releases[current]
        expected = {
            f"api::{member}"
            for member in MEMBERS
            if old_clients[member] and not new_clients[member]
        }
        actual = answer(before, after)
        removed = {
            symbol for kind, symbol in actual["findings"] if kind == "CONSTANT_REMOVED"
        }
        if removed != expected or (actual["verdict"] == "API_BREAK") != bool(expected):
            raise ValueError(
                f"{backend}/{edition} {prior} to {current}: {actual}, expected {expected}"
            )
    before = releases["all"][0]
    for control in CONTROLS:
        after = releases[control][0]
        if any(
            kind == "CONSTANT_REMOVED" for kind, _ in answer(before, after)["findings"]
        ):
            raise ValueError(
                f"{backend}/{edition}: {control} incorrectly loses an imported name"
            )

    def project(row: tuple[str, str, str]) -> tuple[str, str, bool, bool]:
        old, new, member = row
        return old, new, releases[old][1][member], releases[new][1][member]

    projection = {project(row) for row in all_rows}
    if {project(row) for row in compact} != projection or len(compact) != len(
        projection
    ):
        raise ValueError(
            "compiler acceptance observations disagree with the Lean schedule"
        )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "reference_scenarios": len(all_rows),
        "executed_scenarios": len(selected),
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
