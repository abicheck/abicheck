"""Replay pack-selected callbacks with a known or unknown outer array bound."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, GRAMMAR_HEAD
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/pack_index_array_returns.csv"
)
PROBES = {"probe_pointer": "*", "probe_lvalue": "&", "probe_rvalue": "&&"}
CONTROL = "control_array"


class State(NamedTuple):
    index: int
    bounded: int
    spelling: int = 0


def expected_returns(state: State) -> dict[str, str]:
    selected = ("int", "long")[state.index]
    outer = "[3]" if state.bounded else "[]"
    return {
        **{
            name: f"{selected} (*({indirection}){outer}[2])(char)"
            for name, indirection in PROBES.items()
        },
        CONTROL: "void (*(*)[][2])(short)",
    }


def compile_release(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    index = f"0 + {state.index}" if state.spelling else str(state.index)
    outer = "3" if state.bounded else ""
    signatures = {
        **{name: f"api::Grid {indirection}" for name, indirection in PROBES.items()},
        CONTROL: "control::Grid *",
    }
    header.write_text(
        "\n".join(
            [
                "#pragma once",
                "template<unsigned I, class... T> using Pick = T...[I];",
                "namespace api {",
                f"using Selected = Pick<{index}, int (*)(char), long (*)(char)>;",
                "using Row = Selected[2];",
                f"typedef Row Grid[{outer}];",
                "}",
                "namespace control {",
                f"using Selected = Pick<{index}, void (*)(short), void (*)(short)>;",
                "using Row = Selected[2];",
                "typedef Row Grid[];",
                "}",
                *(
                    f'extern "C" auto {name}() -> {signature};'
                    for name, signature in signatures.items()
                ),
                "",
            ]
        ),
        encoding="utf-8",
    )
    bodies = {
        "probe_pointer": "return &grid;",
        "probe_lvalue": "return grid;",
        "probe_rvalue": "return static_cast<api::Grid &&>(grid);",
        CONTROL: "return nullptr;",
    }
    source = "\n".join(
        (
            '#include "api.hpp"',
            "static api::Row grid[3];",
            *(
                f'extern "C" auto {name}() -> {signature} {{ {bodies[name]} }}'
                for name, signature in signatures.items()
            ),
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
        source,
    )
    symbols = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in symbols.splitlines()} != signatures.keys():
        raise ValueError(f"unexpected exports in {library}")

    # Independently check the exact client types, including that each axis can
    # distinguish a release even when the other axis is fixed.
    expected = expected_returns(state)
    alternatives = (
        expected_returns(state._replace(index=1 - state.index)),
        expected_returns(state._replace(bounded=1 - state.bounded)),
    )
    check_client_types(root, cc, flag, expected, alternatives)

    snapshot = inspect(library, header, backend, [flag], castxml_compiler=cc)
    observed = {
        function.name: function.resolved_pack_index_return
        for function in snapshot.declarations.functions
        if function.name in signatures
    }
    if observed != expected:
        raise ValueError(f"{backend} {state}: expected {expected}, got {observed}")
    return snapshot


def check_client_types(
    root: Path,
    cc: str,
    flag: str,
    expected: dict[str, str],
    alternatives: tuple[dict[str, str], ...] = (),
) -> None:
    checks = ['#include "api.hpp"']
    for name, spelling in expected.items():
        checks.append(f"using Expected_{name} = {spelling};")
        checks.append(
            f"static_assert(__is_same(decltype(&{name}), Expected_{name} (*)()));"
        )
    for index, candidate in enumerate(alternatives):
        for name in PROBES:
            checks.append(f"using Other_{index}_{name} = {candidate[name]};")
            checks.append(
                f"static_assert(!__is_same(decltype(&{name}), Other_{index}_{name} (*)()));"
            )
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "\n".join(checks),
    )


def replay(root: Path, cc: str, backend: str, *, reduced: bool = False) -> dict:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    states = [State(*parts) for parts in product(range(2), repeat=3)]
    releases = {
        state: compile_release(
            root / "-".join(map(str, state)), cc, flag, backend, state
        )
        for state in states
    }
    with TABLE.open(encoding="utf-8") as table:
        certified = [tuple(map(int, row)) for row in csv.reader(table)]
    chosen = [state for state in states if not reduced or state.spelling == 0]
    rows, compact = {}, {}
    for old, new in product(chosen, repeat=2):
        key = (*old[:2], *new[:2])
        findings = answer(releases[old], releases[new])["findings"]
        changed = {name for kind, name in findings if kind == "FUNC_RETURN_CHANGED"}
        expected = set(PROBES) if old[:2] != new[:2] else set()
        if changed != expected:
            raise ValueError(
                f"{backend} {old} to {new}: expected {expected}, got {changed}"
            )
        row = {
            "old": expected_returns(old),
            "new": expected_returns(new),
            "findings": sorted(changed),
        }
        rows[old, new] = key, row
        if old.spelling == new.spelling == 0:
            compact[key] = row
    if len(certified) != len(compact) or set(certified) != compact.keys():
        raise ValueError("compiled comparisons differ from the Lean schedule")
    if any(row != compact[key] for key, row in rows.values()):
        raise ValueError("the compact schedule changes the observed projection")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [compact[key] for key in certified],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="abiforge-pack-index-array-returns-"
    ) as tmp:
        receipt = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
