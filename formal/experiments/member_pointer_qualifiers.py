"""Replay direct member function pointer ref and exception qualifiers."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.parameter_interactions import (
    MEMBER_REF_QUALIFIERS,
    member_pointer_case,
    member_pointer_spelling,
)
from abiforge.run.parameter_interactions import _names, replay_cases
from abiforge.run.single_factors import DRAFT, run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/member_pointer_qualifiers.csv"
RECEIVERS = ((True, True), (True, False), (False, True))
CLIENT = """
#include "api.hpp"
#include <type_traits>
#include <utility>
namespace owners { struct A {}; }
template<class Member, class Object>
auto accepts(int) -> decltype((std::declval<Object>().*std::declval<Member>())(0), std::true_type{});
template<class Member, class Object>
auto accepts(...) -> std::false_type;
template<class Declaration, class Member>
auto accepts_argument(int) -> decltype(std::declval<Declaration&>()(std::declval<Member>()), std::true_type{});
template<class Declaration, class Member>
auto accepts_argument(...) -> std::false_type;
"""


def replay(
    root: Path,
    cc: str,
    std: str,
    backend: str,
    *,
    reduced: bool,
    alias: str | None = None,
) -> dict[str, Any]:
    edition = STANDARD_BY_NAME[std]
    compiler_flag = std_flag_for_driver(cc, edition)
    if compiler_flag is None:
        raise ValueError(f"{cc} cannot select {std}")
    refs = range(len(MEMBER_REF_QUALIFIERS))
    specs = (False, True) if edition.year >= 2017 else (False,)
    states = tuple(product(refs, specs, specs))
    all_pairs = tuple((before, after) for before in states for after in states)
    if edition.year >= 2017 and reduced:
        with TABLE.open(encoding="utf-8", newline="") as file:
            pairs = [
                ((int(a), b == "1", False), (int(c), d == "1", False))
                for a, b, c, d in csv.reader(file)
            ]
        if len(pairs) != len(set(pairs)) or set(pairs) != {
            (a, b) for a, b in all_pairs if not a[2] and not b[2]
        }:
            raise ValueError("The Lean table must cover every ordered qualifier pair")
    else:
        pairs = list(all_pairs)
    cases = tuple(member_pointer_case(a, b) for a, b in pairs)
    report = replay_cases(root, cc, std, backend, cases, reference=True, alias=alias)

    for index, side in enumerate(("old", "new")):
        client = [CLIENT]
        for i, (case, pair) in enumerate(zip(cases, pairs, strict=True)):
            ref, no_throw, _ = pair[index]
            actual = f"Member{i}"
            throwing = member_pointer_spelling((ref, False, False))
            client.append(f"using {actual} = {member_pointer_spelling(pair[index])};")
            for receiver, accepted in zip(("&", "&&"), RECEIVERS[ref], strict=True):
                client.append(
                    f"static_assert(decltype(accepts<{actual}, owners::A{receiver}>(0))::value "
                    f'== {str(accepted).lower()}, "member invocation");'
                )
            for name in _names(case):
                client.append(
                    f"static_assert(decltype(accepts_argument<decltype({name}), {throwing}>(0))::value "
                    f'== {str(not no_throw).lower()}, "throwing member argument to {name}");'
                )
        run(
            [
                cc,
                f"-std={compiler_flag}",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            root / side,
            "\n".join(client),
        )
    for row, case, (before, after) in zip(report["rows"], cases, pairs, strict=True):
        expected = [] if case.same_type else ["FUNC_PARAMS_CHANGED"]
        if (
            row["static"] != "matched"
            or row["c_findings"] != expected
            or not row["import_attribution"]
        ):
            raise ValueError(row)
        row["before"], row["after"] = before, after
        row["receiver_acceptance"] = (RECEIVERS[before[0]], RECEIVERS[after[0]])
        row["throwing_acceptance"] = (not before[1], not after[1])
    report["full_cells"] = len(all_pairs)
    report["reference"] = not reduced
    if alias is not None:
        report["alias"] = alias
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=DRAFT, default="c++17")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--alias", choices=("typedef", "using"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-member-pointer-") as work:
        report = replay(
            Path(work),
            args.cc,
            args.std,
            args.backend,
            reduced=args.reduced,
            alias=args.alias,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
