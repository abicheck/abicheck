"""Replay enum underlying operands and Clang's preservation calling conventions."""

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

PRESERVATION_SPELLINGS = (
    "",
    "__attribute__((preserve_most)) ",
    "__attribute__((__preserve_most__)) ",
    "__attribute__((preserve_all)) ",
    "__attribute__((__preserve_all__)) ",
)
PRESERVATION_IDS = (0, 1, 1, 2, 2)


class Profile(NamedTuple):
    name: str
    declaration: str
    base_types: tuple[str, str]


PROFILES = (
    Profile("sign", "enum class", ("int", "unsigned int")),
    Profile("width", "enum", ("unsigned int", "unsigned long")),
)


def _enum_declarations() -> tuple[list[str], list[str]]:
    before: list[str] = []
    after: list[str] = []
    for profile, old, new in product(PROFILES, (0, 1), (0, 1)):
        suffix = f"{profile.name}_{old}_{new}"
        for declarations, state in ((before, old), (after, new)):
            declarations.append(
                f"{profile.declaration} Tag_{suffix} : {profile.base_types[state]} "
                f"{{ Entry_{suffix} }};"
            )
    return before, after


def _slot_type(
    profile: Profile, tag: str, state: OperandState, *, alias_template: bool
) -> str:
    trait = (
        f"std::underlying_type_t<{tag}>"
        if alias_template
        else f"typename std::underlying_type<{tag}>::type"
    )
    return (profile.base_types[state.operand], f"__underlying_type({tag})", trait)[
        state.spelling
    ]


def _underlying_cases(year: int, *, reduced: bool) -> Iterator[Case]:
    for profile, returns_operand, member, (index, (old, new)) in product(
        PROFILES, (False, True), (False, True), enumerate(type_spelling_pairs(reduced))
    ):
        name = f"Alias_{profile.name}_{int(returns_operand)}_{int(member)}_{index}"
        tag = f"Tag_{profile.name}_{old.operand}_{new.operand}"
        alias_template = year >= 2014 and profile.name == "width"
        declarations = [
            callable_with_slot(
                name,
                _slot_type(profile, tag, state, alias_template=alias_template),
                returns_operand,
                member,
                year >= 2017,
                state.callback,
            )
            for state in (old, new)
        ]
        yield Case(name, profile.name, *declarations, old[:2] != new[:2])


def _preservation_pairs(
    reduced: bool,
) -> Iterator[tuple[ConventionState, ConventionState]]:
    # Keep one spelling for each convention and use a named leaf in the reduced schedule.
    spellings = (0, 1, 3) if reduced else range(len(PRESERVATION_SPELLINGS))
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
    preservation: bool = False,
) -> dict:
    compiler = run([cc, "--version"], root).stdout.splitlines()[0]
    if preservation:
        target = run([cc, "-dumpmachine"], root).stdout.strip()
        if (
            "clang" not in compiler.lower()
            or not target.startswith("x86_64-")
            or "linux" not in target
        ):
            raise ValueError(
                f"preservation replay requires Clang targeting x86-64 Linux, got {compiler} ({target})"
            )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    if preservation:
        variants = convention_profile_cases(
            "preservation",
            PRESERVATION_SPELLINGS,
            PRESERVATION_IDS,
            _preservation_pairs(reduced),
            config.year >= 2017,
        )
        before, after = [], []
        includes = ""
    else:
        variants = _underlying_cases(config.year, reduced=reduced)
        before, after = _enum_declarations()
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
    parser.add_argument("--preservation", action="store_true")
    args = parser.parse_args()
    compiler = args.cc or ("clang++" if args.preservation else "g++")
    with tempfile.TemporaryDirectory(
        prefix="abiforge-underlying-preservation-"
    ) as directory:
        report = replay(
            Path(directory),
            compiler,
            args.std,
            args.backend,
            reduced=args.reduced,
            preservation=args.preservation,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
