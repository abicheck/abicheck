"""Replay independent pack-selected returns on two C++ overloads."""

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
from abiforge.run.pack_index_array_returns import TABLE
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

PROBES = {"short": "_ZN3api5probeEs", "long": "_ZN3api5probeEl"}
CONTROL = "_ZN3api5probeEc"


class State(NamedTuple):
    short_index: int
    long_index: int
    spelling: int = 0


def expected_returns(state: State) -> dict[str, str]:
    return {
        symbol: f"{('int', 'long')[index]} (*(*)[][2])(char)"
        for symbol, index in zip(PROBES.values(), state[:2], strict=True)
    }


def check_client_types(root: Path, cc: str, flag: str, returns: dict[str, str]) -> None:
    checks = ['#include "api.hpp"']
    for parameter, symbol in PROBES.items():
        checks.append(f"using Expected_{parameter} = {returns[symbol]};")
        checks.append(
            f"static_assert(__is_same(decltype(api::probe({parameter}{{}})), Expected_{parameter}));"
        )
        checks.append(
            f"Expected_{parameter} import_{parameter}({parameter} value) {{ return api::probe(value); }}"
        )
    checks.append("static_assert(__is_same(decltype(api::probe('c')), int *));")
    checks.append("int *import_control(char value) { return api::probe(value); }")
    client = root / "client.o"
    run(
        [cc, flag, "-pedantic-errors", "-x", "c++", "-", "-c", "-o", client],
        root,
        "\n".join(checks),
    )
    imports = run(["nm", "-u", client], root).stdout
    if {line.split()[-1] for line in imports.splitlines()} != {
        *PROBES.values(),
        CONTROL,
    }:
        raise ValueError(f"unexpected client imports in {root}")


def compile_release(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> AbiSnapshot:
    root.mkdir()
    header, library = root / "api.hpp", root / "libprobe.so"
    short, long = (f"0 + {i}" if state.spelling else str(i) for i in state[:2])
    header.write_text(
        f"""#pragma once
namespace types {{
template<unsigned I, class... T> using Pick = T...[I];
using Short = Pick<{short}, int (*)(char), long (*)(char)>;
using Long = Pick<{long}, int (*)(char), long (*)(char)>;
using ShortRow = Short[2];
using LongRow = Long[2];
using ShortGrid = ShortRow[];
using LongGrid = LongRow[];
}}
namespace api {{
namespace types {{ using ShortGrid = int; }}
auto probe(short) -> ::types::ShortGrid *;
auto probe(long) -> ::types::LongGrid *;
auto probe(char) -> types::ShortGrid *;
}}
""",
        encoding="utf-8",
    )
    source = """#include "api.hpp"
auto api::probe(short) -> ::types::ShortGrid * { return nullptr; }
auto api::probe(long) -> ::types::LongGrid * { return nullptr; }
auto api::probe(char) -> types::ShortGrid * { return nullptr; }
"""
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
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != {
        *PROBES.values(),
        CONTROL,
    }:
        raise ValueError(f"unexpected exports in {library}")
    check_client_types(root, cc, flag, expected_returns(state))
    return inspect(library, header, backend, [flag], castxml_compiler=cc)


def replay(root: Path, cc: str, backend: str, *, reduced: bool = False) -> dict:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    states = [State(*parts) for parts in product(range(2), repeat=3)]
    flag = f"-std={standard}"
    releases = {
        state: compile_release(
            root / "-".join(map(str, state)), cc, flag, backend, state
        )
        for state in states
    }
    observations = {}
    for state, snapshot in releases.items():
        observed = {
            fn.mangled: fn.resolved_pack_index_return
            for fn in snapshot.declarations.functions
            if fn.mangled in {*PROBES.values(), CONTROL}
            and fn.resolved_pack_index_return is not None
        }
        if observed != expected_returns(state):
            raise ValueError(
                f"{backend} {state}: unexpected return evidence {observed}"
            )
        observations[state] = observed

    def compare(old: State, new: State) -> dict:
        before, after = observations[old], observations[new]
        findings = answer(releases[old], releases[new])["findings"]
        changed = sorted(
            symbol for kind, symbol in findings if kind == "FUNC_RETURN_CHANGED"
        )
        expected = sorted(
            symbol for symbol in before if before[symbol] != after[symbol]
        )
        if changed != expected:
            raise ValueError(
                f"{backend} {old} → {new}: expected {expected}, got {changed}"
            )
        return {"old": before, "new": after, "findings": changed}

    with TABLE.open(encoding="utf-8") as table:
        keys = [tuple(map(int, row)) for row in csv.reader(table)]
    canonical = [
        (State(old_short, old_long), State(new_short, new_long))
        for old_short, old_long, new_short, new_long in keys
    ]
    states_without_spelling = [state for state in states if not state.spelling]
    if len(canonical) != len(set(canonical)) or set(canonical) != set(
        product(states_without_spelling, repeat=2)
    ):
        raise ValueError("invalid Lean schedule for ordered overload states")
    pairs = canonical if reduced else product(states, repeat=2)
    rows = {(old, new): compare(old, new) for old, new in pairs}
    for (old, new), row in rows.items():
        if row != rows[old._replace(spelling=0), new._replace(spelling=0)]:
            raise ValueError("the compact schedule changes overload attribution")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in canonical],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="abiforge-pack-index-overload-returns-"
    ) as tmp:
        receipt = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
