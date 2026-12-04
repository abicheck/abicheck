"""Replay C++26 type-pack indexing that selects an entire callable pointer."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, GRAMMAR_HEAD
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

# These four ordered pairs use the Fin 4 schedule exported by PackIndexing.lean.
PROFILES = {
    "Free": ("Result (*)(char)", "OtherResult (*)(char)"),
    "Nested": ("Result (*)(int (*)(char))", "Result (*)(long (*)(char))"),
    "Member": ("Result (Owner::*)(char) const &", "Result (Owner::*)(char) const &&"),
    "Exception": (
        "Result (Owner::*)(char) const",
        "Result (Owner::*)(char) const noexcept",
    ),
}
TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/pack_indexing.csv"
CONTROLS = frozenset({"Repeated", "Ignored"})


def compile_release(
    root: Path, cc: str, flag: str, backend: str, index: int, spelling: int
) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    expr = (str(index), f"0 + {index}")[spelling]
    header.write_text(
        "\n".join(
            [
                "#pragma once",
                "struct Owner {};",
                "struct Result {};",
                "struct OtherResult {};",
                f"enum : unsigned {{ Index = {expr} }};",
                "template<unsigned I, class... T> using Pick = T...[I];",
                "namespace api {",
                *(
                    f"using {name} = Pick<Index, {first}, {second}>;"
                    for name, (first, second) in PROFILES.items()
                ),
                "using Repeated = Pick<Index, Result (*)(int), Result (*)(int)>;",
                "template<class T> using Ignore = unsigned;",
                "using Ignored = Ignore<Pick<Index, int (*)(char), long (*)(char)>>;",
                "}",
                'extern "C" int anchor();',
                "",
            ]
        ),
        encoding="utf-8",
    )
    assertions = [
        f"static_assert(__is_same(api::{name}, {types[index]}));\n"
        f"static_assert(!__is_same(api::{name}, {types[1 - index]}));"
        for name, types in PROFILES.items()
    ]
    client = "\n".join(
        [
            '#include "api.hpp"',
            *assertions,
            "static_assert(__is_same(api::Repeated, Result (*)(int)));",
            "static_assert(__is_same(api::Ignored, unsigned));",
        ]
    )
    run([cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"], root, client)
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
        '#include "api.hpp"\nextern "C" int anchor() { return 0; }\n',
    )
    return inspect(library, header, backend, [flag], castxml_compiler=cc)


def replay(
    root: Path, cc: str, backend: str, *, reduced: bool = False
) -> dict[str, Any]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    states = tuple(product(range(2), repeat=2))
    releases = {
        state: compile_release(
            root / f"{state[0]}-{state[1]}", cc, flag, backend, *state
        )
        for state in states
    }
    with TABLE.open(encoding="utf-8") as table:
        certified = [tuple(map(int, row)) for row in csv.reader(table)]
    chosen = tuple(state for state in states if not reduced or state[1] == 0)
    rows, compact = {}, {}
    for old, new in product(chosen, repeat=2):
        findings = answer(releases[old], releases[new])["findings"]
        symbols = {
            symbol for kind, symbol in findings if kind == "TYPEDEF_BASE_CHANGED"
        }
        for profile, (name, (first, second)) in enumerate(PROFILES.items()):
            pair = (first, second)
            row = {
                "profile": name,
                "old": pair[old[0]],
                "new": pair[new[0]],
                "changed": name in symbols,
            }
            rows[profile, old, new] = row
            if old[1] == new[1] == 0:
                compact[profile, old[0], new[0]] = row
        expected = set(PROFILES) if old[0] != new[0] else set()
        observed = symbols & (PROFILES.keys() | CONTROLS)
        if observed != expected:
            raise ValueError(
                f"{backend} {old} to {new}: expected {sorted(expected)}, got {sorted(observed)}"
            )
    if len(certified) != len(compact) or set(certified) != compact.keys():
        raise ValueError("compiled compact rows differ from the Lean schedule")
    for (profile, old, new), row in rows.items():
        if row != compact[profile, old[0], new[0]]:
            raise ValueError("the compact schedule changes the observed projection")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(PROFILES) * len(states) ** 2,
        "compact_scenarios": len(certified),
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
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
