"""Replay direct class-scope enumerator access across header releases."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.using_enum import (
    MEMBERS,
    RECORD_CLIENTS,
    RECORD_CONTROLS,
    RECORD_STATES,
    record_accepts,
    record_header,
)
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS, build_release

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/using_enum_access.csv"


def build(
    root: Path, cc: str, flag: str, backend: str, state: str
) -> tuple[AbiSnapshot, dict[str, bool]]:
    checks = (
        "static_assert(sizeof(api::Port) == sizeof(int));\n"
        "static_assert(static_cast<int>(api::status::busy) == 11);\n"
        "static_assert(static_cast<int>(control::ready) == 42);\n"
    )
    api, library = build_release(root, cc, flag, record_header(state), checks)
    observed = {}
    for client in RECORD_CLIENTS:
        assertions = "\n".join(
            f"static_assert(static_cast<int>(api::Port::{member}) == {value});"
            for member, value in MEMBERS.items()
        )
        if client == "derived":
            assertions = f"struct Derived : api::Port {{\n{assertions}\n}};"
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n' + assertions + "\n",
            check=False,
        )
        observed[client] = result.returncode == 0
        if observed[client] != record_accepts(state, client):
            raise ValueError(
                f"{state} {client}: unexpected lookup result {result.stderr}"
            )
        if result.returncode:
            reasons = (
                ("no member named", "is not a member")
                if state == "absent"
                else ("private" if state == "default-private" else state,)
            )
            if result.returncode != 1 or not any(
                reason in result.stderr for reason in reasons
            ):
                raise ValueError(
                    f"{state} {client}: compiler lacked the expected lookup diagnostic: {result.stderr}"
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
        for state in (*RECORD_STATES, *RECORD_CONTROLS)
    }
    with TABLE.open() as source:
        compact = [
            (RECORD_STATES[a], RECORD_STATES[b], RECORD_CLIENTS[c])
            for a, b, c in (map(int, row) for row in csv.reader(source))
        ]
    all_rows = list(product(RECORD_STATES, RECORD_STATES, RECORD_CLIENTS))
    selected = compact if reduced else all_rows

    for prior, current in product(RECORD_STATES, repeat=2):
        before, old_clients = releases[prior]
        after, new_clients = releases[current]
        loses_access = any(
            old_clients[client] and not new_clients[client] for client in RECORD_CLIENTS
        )
        kind = "CONSTANT_REMOVED" if current == "absent" else "CONSTANT_CHANGED"
        expected = (
            {(kind, f"api::Port::{name}") for name in MEMBERS}
            if loses_access
            else set()
        )
        actual = answer(before, after)
        if (
            set(actual["findings"]) != expected
            or (actual["verdict"] == "API_BREAK") != loses_access
        ):
            raise ValueError(
                f"{backend}/{edition} {prior} to {current}: {actual}, expected {expected}"
            )

    before = releases["public"][0]
    for control in RECORD_CONTROLS:
        actual = answer(before, releases[control][0])
        kind = "CONSTANT_CHANGED"
        expected = (
            {(kind, f"api::Port::{name}") for name in MEMBERS}
            if control == "default-private"
            else set()
        )
        actual_imports = {
            (kind, name)
            for kind, name in actual["findings"]
            if kind in {"CONSTANT_REMOVED", "CONSTANT_CHANGED"}
            and name.startswith("api::Port::")
        }
        if actual_imports != expected:
            raise ValueError(
                f"{backend}/{edition} {control}: {actual}, expected {expected}"
            )

    def project(row: tuple[str, str, str]) -> tuple[str, str, bool, bool]:
        old, new, client = row
        return old, new, releases[old][1][client], releases[new][1][client]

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
        "checker_release_pairs": len(RECORD_STATES) ** 2,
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
