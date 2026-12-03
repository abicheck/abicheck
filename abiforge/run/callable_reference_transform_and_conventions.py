"""Replay reference removal and additional Clang calling conventions."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Iterator
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_deduced_types import (
    State as OperandState,
    callable_with_slot,
    type_spelling_pairs,
)
from abiforge.run.callable_sibling_indirections import State as ConventionState
from abiforge.run.callable_specializations_and_vectorcall import (
    Case,
    convention_profile_cases,
)
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

CONVENTIONS = ("swiftcall", "swiftasynccall", "preserve_none")
CONVENTION_SPELLINGS = ("",) + tuple(
    f"__attribute__(({spelling})) "
    for name in CONVENTIONS
    for spelling in (name, f"__{name}__")
)
CONVENTION_IDS = (0, 1, 1, 2, 2, 3, 3)


class Profile(NamedTuple):
    name: str
    reference: str
    result_types: tuple[str, str]


PROFILES = (
    Profile("lvalue", "&", ("int const", "long const")),
    Profile("rvalue_callable", "&&", ("int (*)(char)", "int (*)(long)")),
)


def _reference_declarations() -> tuple[list[str], list[str]]:
    before: list[str] = []
    after: list[str] = []
    for profile, old, new in product(PROFILES, (0, 1), (0, 1)):
        suffix = f"{profile.name}_{old}_{new}"
        for declarations, state in ((before, old), (after, new)):
            declarations.extend(
                (
                    f"using Base_{suffix} = {profile.result_types[state]};",
                    f"using Arg_{suffix} = Base_{suffix} {profile.reference};",
                )
            )
    return before, after


def _slot_type(
    profile: Profile, arg: str, state: OperandState, *, alias_template: bool
) -> str:
    trait = (
        f"std::remove_reference_t<{arg}>"
        if alias_template
        else f"typename std::remove_reference<{arg}>::type"
    )
    return (profile.result_types[state.operand], f"__remove_reference_t({arg})", trait)[
        state.spelling
    ]


def _reference_cases(year: int, *, reduced: bool) -> Iterator[Case]:
    for profile, returns_operand, member, (index, (old, new)) in product(
        PROFILES,
        (False, True),
        (False, True),
        enumerate(type_spelling_pairs(reduced, representative=1)),
    ):
        name = f"Alias_{profile.name}_{int(returns_operand)}_{int(member)}_{index}"
        argument = f"Arg_{profile.name}_{old.operand}_{new.operand}"
        alias_template = year >= 2014 and profile.name == "rvalue_callable"
        before, after = (
            callable_with_slot(
                name,
                _slot_type(profile, argument, state, alias_template=alias_template),
                returns_operand,
                member,
                year >= 2017,
                state.callback,
            )
            for state in (old, new)
        )
        yield Case(name, profile.name, before, after, old[:2] != new[:2])


def _convention_pairs(
    reduced: bool,
) -> Iterator[tuple[ConventionState, ConventionState]]:
    # One representative per canonical convention, with a named leaf.
    spellings = (0, 1, 3, 5) if reduced else range(len(CONVENTION_SPELLINGS))
    named = (1,) if reduced else (0, 1)
    states = [ConventionState(*state) for state in product(spellings, (0, 1), named)]
    return product(states, repeat=2)


def replay(
    root: Path,
    cc: str,
    edition: str,
    backend: str,
    *,
    reduced: bool,
    conventions: bool = False,
) -> dict:
    compiler = run([cc, "--version"], root).stdout.splitlines()[0]
    target = run([cc, "-dumpmachine"], root).stdout.strip()
    if (
        "clang" not in compiler.lower()
        or not target.startswith("x86_64-")
        or "linux" not in target
    ):
        raise ValueError(
            f"reference transform and convention replay requires Clang targeting x86-64 Linux, got {compiler} ({target})"
        )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    if conventions:
        variants = convention_profile_cases(
            "conventions",
            CONVENTION_SPELLINGS,
            CONVENTION_IDS,
            _convention_pairs(reduced),
            config.year >= 2017,
        )
        before, after = [], []
        includes = ""
    else:
        variants = _reference_cases(config.year, reduced=reduced)
        before, after = _reference_declarations()
        includes = "#include <type_traits>\n"
    cases = list(variants)
    (root / "owners.hpp").write_text(
        f"#pragma once\n{includes}struct Owner {{}};\n", encoding="utf-8"
    )
    found = check_alias_replay(
        root,
        cc,
        f"-std={standard}",
        backend,
        before + [line for case in cases for line in case.before],
        after + [line for case in cases for line in case.after],
        {case.name: case.changed for case in cases},
    )
    return dict(
        edition=edition,
        backend=backend,
        compiler=compiler,
        rows=[
            dict(
                alias=case.name,
                profile=case.profile,
                expected=case.changed,
                found=case.name in found,
            )
            for case in cases
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--conventions", action="store_true")
    args = parser.parse_args()
    compiler = args.cc or "clang++"
    with tempfile.TemporaryDirectory(
        prefix="abiforge-reference-conventions-"
    ) as directory:
        report = replay(
            Path(directory),
            compiler,
            args.std,
            args.backend,
            reduced=args.reduced,
            conventions=args.conventions,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
