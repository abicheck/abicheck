"""Verify C++ designated-initializer name and order changes at stable offsets."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.aggregate_designators import (
    CLIENTS,
    State,
    accepts,
    client,
    field_name,
    header,
    order,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/aggregate_designators.csv"
)
STATES: tuple[State, ...] = tuple(product((False, True), repeat=2))


def build(root: Path, cc: str, flag: str, backend: str, state: State) -> AbiSnapshot:
    root.mkdir()
    api = root / "api.hpp"
    api.write_text(header(state))
    library = root / "libprobe.so"
    checks = (
        "static_assert(__is_aggregate(api::Packet));\n"
        "static_assert(sizeof(api::Packet) == sizeof(int));\n"
        "static_assert(alignof(api::Packet) == alignof(int));\n"
        + "".join(
            f"static_assert(__builtin_offsetof(api::Packet, {member}) == 0);\n"
            for member in (*order(state), "value")
        )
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
        + checks
        + "int anchor(const api::Packet& p) { return p.value; }\n",
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {row.split()[-1] for row in exports} != {"anchor"}:
        raise ValueError("designator edit changed the ELF export inventory")
    return inspect(library, api, backend, [flag])


def _check(before: AbiSnapshot, after: AbiSnapshot, old: State, new: State) -> None:
    expected = []
    if old[0] != new[0]:
        expected = [("FIELD_RENAMED", "Packet", field_name(old), field_name(new))]
    elif old[1] != new[1]:
        expected = [
            (
                "AGGREGATE_DESIGNATOR_ORDER_CHANGED",
                "api::Packet",
                ", ".join((*order(old), "value")),
                ", ".join((*order(new), "value")),
            )
        ]
    judgement = CHECKER.judge(before, after)
    verdict, findings = judgement.verdict, judgement.findings
    actual = [(f.kind, f.symbol, f.old_value, f.new_value) for f in findings]
    if actual != expected or verdict != ("API_BREAK" if expected else "NO_CHANGE"):
        raise ValueError(f"{old} to {new}: {verdict} {actual}, expected {expected}")


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    paths = {state: root / f"release-{i}" for i, state in enumerate(STATES)}
    releases = {
        state: build(paths[state], cc, flag, backend, state) for state in STATES
    }
    full = list(product(STATES, STATES, CLIENTS))
    outcomes = {}
    for old, new, role in full:
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            paths[new],
            '#include "api.hpp"\n' + client(old, role),
            check=False,
        )
        accepted = result.returncode == 0
        if accepted != accepts(old, new, role) or (
            not accepted
            and (
                result.returncode != 1
                or not any(
                    text in result.stderr
                    for text in ("designator", "non-static data member")
                )
            )
        ):
            raise ValueError(
                f"{old} to {new} {role}: unexpected client result: {result.stderr}"
            )
        outcomes[old, new, role] = accepted

    with TABLE.open() as source:
        compact = [
            ((bool(a), bool(b)), (bool(c), bool(d)), CLIENTS[role])
            for a, b, c, d, role in (map(int, row) for row in csv.reader(source))
        ]

    def observe(row: tuple[State, State, str]) -> tuple[State, State, bool, bool]:
        old, new, role = row
        return old, new, outcomes[old, old, role], outcomes[row]

    projection = {observe(row) for row in full}
    compact_rows = [observe(row) for row in compact]
    if set(compact_rows) != projection or len(compact_rows) != len(projection):
        raise ValueError(
            "the compiler acceptance results disagree with Lean's schedule"
        )
    for old, new in product(STATES, repeat=2):
        _check(releases[old], releases[new], old, new)
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "reference_scenarios": len(full),
        "executed_scenarios": len(compact if reduced else full),
        "checker_release_pairs": len(STATES) ** 2,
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
