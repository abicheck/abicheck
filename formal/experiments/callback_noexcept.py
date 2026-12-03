"""Replay direct callback exception specifications with C and C++ linkage."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.noexcept_overrides import STATES
from abiforge.model.parameter_interactions import callback_noexcept_case
from abiforge.run.parameter_interactions import _names, replay_cases
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/callback_noexcept.csv"
EDITIONS = ("c++17", "c++20", "c++23", "c++26")


def replay(
    root: Path,
    compiler: str,
    standard: str,
    backend: str,
    *,
    reduced: bool,
    alias: str | None = None,
) -> dict:
    language_flag = std_flag_for_driver(compiler, STANDARD_BY_NAME[standard])
    if language_flag is None:
        raise ValueError(f"{compiler} cannot select {standard}")
    full = dict(
        (callback_noexcept_case(a, b), (a, b)) for a, b in product(STATES, repeat=2)
    )
    specs = {"0": False, "1": True}
    with TABLE.open(encoding="utf-8", newline="") as table:
        compact = [
            callback_noexcept_case((specs[old], False), (specs[new], False))
            for old, new in csv.reader(table)
        ]
    selected = compact if reduced else list(full)
    if len(compact) != len(set(compact)) or set(compact) != {
        c for c in full if c.selected
    }:
        raise ValueError("The Lean table must cover every ordered specification pair")
    report = replay_cases(
        root, compiler, standard, backend, tuple(selected), reference=True, alias=alias
    )

    for side, index in (("old", 0), ("new", 1)):
        client = ['#include "api.hpp"', "#include <type_traits>"]
        for case in selected:
            spec = full[case][index][0]
            accepts_throwing = str(not spec).lower()
            for name in _names(case):
                client.extend(
                    (
                        f"static_assert(std::is_invocable_v<decltype({name}), int (*)(int)> == {accepts_throwing});",
                        f"static_assert(std::is_invocable_v<decltype({name}), int (*)(int) noexcept>);",
                        f"static_assert(!noexcept({name}(nullptr)));",
                    )
                )
        run(
            [
                compiler,
                f"-std={language_flag}",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            root / side,
            "\n".join(client),
        )

    for case, row in zip(selected, report["rows"], strict=True):
        before, after = full[case]
        expected = [] if case.same_type else ["FUNC_PARAMS_CHANGED"]
        if (
            row["static"] != "matched"
            or row["c_findings"] != expected
            or not row["import_attribution"]
        ):
            raise ValueError(row)
        row["before"], row["after"] = before, after
        row["throwing_client_acceptance"] = (not before[0], not after[0])
    report["reference"] = not reduced
    report["full_cells"] = len(full)
    if alias is not None:
        report["alias"] = alias
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--alias", choices=("typedef", "using"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-callback-noexcept-") as root:
        report = replay(
            Path(root),
            args.cc,
            args.std,
            args.backend,
            reduced=args.reduced,
            alias=args.alias,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
