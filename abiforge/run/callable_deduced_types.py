"""Replay concrete decltype operands and Clang's x86-64 regcall convention."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Iterator
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_specializations_and_vectorcall import (
    Case,
    _prototype_state,
    convention_cases,
)
from abiforge.run.nested_callable_aliases import SCHEDULE, check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver


class State(NamedTuple):
    operand: int
    callback: int
    spelling: int


class Profile(NamedTuple):
    name: str
    types: tuple[str, str]
    parenthesized: bool = False


PROFILES = (
    Profile("value", ("int", "long")),
    Profile("reference", ("int &", "int const &"), parenthesized=True),
    Profile("callable", ("int (*)(char)", "int (*)(long)")),
)


def type_spelling_pairs(
    reduced: bool, *, representative: int = 2
) -> list[tuple[State, State]]:
    if reduced:
        with SCHEDULE.open(encoding="utf-8", newline="") as stream:
            rows = (tuple(map(int, record)) for record in csv.reader(stream))
            return [
                (State(*row[:2], representative), State(*row[3:5], representative))
                for row in rows
            ]
    states = [State(*values) for values in product((0, 1), (0, 1), range(3))]
    return list(product(states, repeat=2))


def _operands() -> tuple[list[str], list[str]]:
    before: list[str] = []
    after: list[str] = []
    for profile, old, new in product(PROFILES, (0, 1), (0, 1)):
        name = f"{profile.name}_{old}_{new}"
        for declarations, state in ((before, old), (after, new)):
            operand = profile.types[state]
            value_type = (
                operand.removesuffix(" &") if profile.parenthesized else operand
            )
            declarations.extend(
                (
                    f"using Value_{name} = {value_type};",
                    f"using Result_{name} = {operand};",
                    f"extern Value_{name} value_{name};",
                    f"Result_{name} produce_{name}();",
                )
            )
    return before, after


def _declarations(
    name: str,
    operand_name: str,
    profile: Profile,
    returns_operand: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, ...]:
    value = f"value_{operand_name}"
    expression = f"({value})" if profile.parenthesized else value
    slot_types = (
        profile.types[state.operand],
        f"decltype({expression})",
        f"decltype(produce_{operand_name}())",
    )
    return callable_with_slot(
        name,
        slot_types[state.spelling],
        returns_operand,
        member,
        exception_types,
        state.callback,
    )


def callable_with_slot(
    name: str,
    slot_type: str,
    returns_operand: bool,
    member: bool,
    exception_types: bool,
    callback_state: int,
) -> tuple[str, ...]:
    pointer, receiver = ("(Owner::*)", " const &") if member else ("(*)", "")
    arg, exception = _prototype_state(exception_types, callback_state)
    callback, slot = f"Callback_{name}", f"Slot_{name}"
    target = (
        f"auto {pointer}({callback}){receiver} -> {slot}"
        if returns_operand
        else f"void {pointer}({callback}, {slot}){receiver}"
    )
    return (
        f"using {slot} = {slot_type};",
        f"using {callback} = int {pointer}({arg}){receiver}{exception};",
        f"using {name} = {target};",
    )


def _deduced_cases(exception_types: bool, *, reduced: bool) -> Iterator[Case]:
    pairs = type_spelling_pairs(reduced)
    for profile, returns_operand, member, (index, (old, new)) in product(
        PROFILES, (False, True), (False, True), enumerate(pairs)
    ):
        name = f"Alias_{profile.name}_{int(returns_operand)}_{int(member)}_{index}"
        operand_name = f"{profile.name}_{old.operand}_{new.operand}"
        yield Case(
            name,
            profile.name,
            _declarations(
                name,
                operand_name,
                profile,
                returns_operand,
                member,
                exception_types,
                old,
            ),
            _declarations(
                name,
                operand_name,
                profile,
                returns_operand,
                member,
                exception_types,
                new,
            ),
            old[:2] != new[:2],
        )


def replay(
    root: Path,
    cc: str,
    edition: str,
    backend: str,
    *,
    reduced: bool,
    regcall: bool = False,
) -> dict:
    compiler = run([cc, "--version"], root).stdout.splitlines()[0]
    if regcall:
        target = run([cc, "-dumpmachine"], root).stdout.strip()
        if (
            "clang" not in compiler.lower()
            or not target.startswith("x86_64-")
            or "linux" not in target
        ):
            raise ValueError(
                f"regcall replay requires Clang targeting x86-64 Linux, got {compiler} ({target})"
            )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    exception_types = config.year >= 2017
    cases = list(
        convention_cases("regcall", exception_types, reduced=reduced)
        if regcall
        else _deduced_cases(exception_types, reduced=reduced)
    )
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    before, after = ([], []) if regcall else _operands()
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
    parser.add_argument("--regcall", action="store_true")
    args = parser.parse_args()
    compiler = args.cc or ("clang++" if args.regcall else "g++")
    with tempfile.TemporaryDirectory(prefix="abiforge-deduced-types-") as directory:
        report = replay(
            Path(directory),
            compiler,
            args.std,
            args.backend,
            reduced=args.reduced,
            regcall=args.regcall,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
