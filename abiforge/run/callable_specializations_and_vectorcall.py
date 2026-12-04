"""Replay nominal template specialization types and Clang's x86-64 vectorcall."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Iterable, Iterator
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_sibling_indirections import State, callable_state_pairs
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

OWNERS = """#pragma once
struct Owner {};
namespace api {
using Signed = int;
using Wide = long;
template<class T> struct Box { int field; };
template<unsigned N> struct Fixed {};
template<class T> struct First {};
template<class T> struct Second {};
template<template<class> class T> struct Binder {};
template<class T, unsigned N = 2> struct Defaulted {};
}
"""
CONVENTION_FIXTURE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/callable_conventions.csv"
)


class Profile(NamedTuple):
    name: str
    types: tuple[str, str]
    named_types: tuple[str, str] | None = None
    distinct: bool = True


PROFILES = (
    Profile(
        "type_argument",
        ("api::Box<int>*", "api::Box<long>*"),
        ("api::Box<api::Signed>*", "api::Box<api::Wide>*"),
    ),
    Profile("integer_argument", ("api::Fixed<2>&", "api::Fixed<3>&")),
    Profile(
        "template_argument", ("api::Binder<api::First>*", "api::Binder<api::Second>*")
    ),
    Profile(
        "member_owner",
        ("int api::Box<int>::*", "int api::Box<long>::*"),
        ("int api::Box<api::Signed>::*", "int api::Box<api::Wide>::*"),
    ),
    Profile(
        "default_argument",
        ("api::Defaulted<int>*", "api::Defaulted<int, 2>*"),
        distinct=False,
    ),
)


class Case(NamedTuple):
    name: str
    profile: str
    before: tuple[str, ...]
    after: tuple[str, ...]
    changed: bool


def _prototype_state(exception_types: bool, state: int) -> tuple[str, str]:
    if exception_types:
        return "char", " noexcept" if state else ""
    return ("char", "long")[state], ""


def _template_declarations(
    name: str,
    profile: Profile,
    returns_slot: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, ...]:
    slot_name, callback = f"Slot_{name}", f"Callback_{name}"
    pointer, receiver = ("(Owner::*)", " const &") if member else ("(*)", "")
    arg, exception = _prototype_state(exception_types, state.callback)
    slot = slot_name if state.named else profile.types[state.sibling]
    target = (
        f"auto {pointer}({callback}){receiver} -> {slot}"
        if returns_slot
        else f"void {pointer}({callback}, {slot}){receiver}"
    )
    named_types = profile.named_types or profile.types
    return (
        f"using {slot_name} = {named_types[state.sibling]};",
        f"using {callback} = int {pointer}({arg}){receiver}{exception};",
        f"using {name} = {target};",
    )


def _template_cases(exception_types: bool, *, reduced: bool) -> Iterator[Case]:
    for profile in PROFILES:
        pairs = callable_state_pairs(reduced, distinct=profile.distinct)
        for returns_slot, member, (index, (old, new)) in product(
            (False, True), (False, True), enumerate(pairs)
        ):
            name = f"Alias_{profile.name}_{int(returns_slot)}_{int(member)}_{index}"
            yield Case(
                name,
                profile.name,
                _template_declarations(
                    name, profile, returns_slot, member, exception_types, old
                ),
                _template_declarations(
                    name, profile, returns_slot, member, exception_types, new
                ),
                old.callback != new.callback
                or (profile.distinct and old.sibling != new.sibling),
            )


def _convention_pairs(reduced: bool) -> list[tuple[State, State]]:
    if reduced:
        with CONVENTION_FIXTURE.open(encoding="utf-8", newline="") as stream:
            rows = (tuple(map(int, record)) for record in csv.reader(stream))
            return [(State(*row[:3]), State(*row[3:])) for row in rows]
    states = [State(*values) for values in product(range(3), (0, 1), (0, 1))]
    return list(product(states, repeat=2))


def _convention_declarations(
    name: str,
    spellings: tuple[str, ...],
    returns_leaf: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, ...]:
    spot = f"Leaf_{name}"
    pointer, receiver = ("Owner::*", " const &") if member else ("*", "")
    arg, exception = _prototype_state(exception_types, state.callback)
    leaf = f"int ({spellings[state.sibling]}{pointer})({arg}){receiver}{exception}"
    slot = spot if state.named else leaf
    target = (
        f"auto ({pointer})(short){receiver} -> {slot}"
        if returns_leaf
        else f"void ({pointer})(short, {slot}){receiver}"
    )
    return f"using {spot} = {leaf};", f"using {name} = {target};"


def convention_cases(
    convention: str, exception_types: bool, *, reduced: bool
) -> Iterator[Case]:
    spellings = ("", f"__{convention} ", f"__attribute__(({convention})) ")
    return convention_profile_cases(
        convention, spellings, (0, 1, 1), _convention_pairs(reduced), exception_types
    )


def convention_profile_cases(
    profile: str,
    spellings: tuple[str, ...],
    convention_ids: tuple[int, ...],
    pairs: Iterable[tuple[State, State]],
    exception_types: bool,
) -> Iterator[Case]:
    for returns_leaf, member, (index, (old, new)) in product(
        (False, True), (False, True), enumerate(pairs)
    ):
        name = f"Alias_{profile}_{int(returns_leaf)}_{int(member)}_{index}"
        yield Case(
            name,
            profile,
            _convention_declarations(
                name, spellings, returns_leaf, member, exception_types, old
            ),
            _convention_declarations(
                name, spellings, returns_leaf, member, exception_types, new
            ),
            (convention_ids[old.sibling], old.callback)
            != (convention_ids[new.sibling], new.callback),
        )


def replay(
    root: Path,
    cc: str,
    edition: str,
    backend: str,
    *,
    reduced: bool,
    vectorcall: bool = False,
) -> dict:
    compiler = run([cc, "--version"], root).stdout.splitlines()[0]
    if vectorcall:
        target = run([cc, "-dumpmachine"], root).stdout.strip()
        if (
            "clang" not in compiler.lower()
            or not target.startswith("x86_64-")
            or "linux" not in target
        ):
            raise ValueError(
                f"vectorcall replay requires Clang targeting x86-64 Linux, got {compiler} ({target})"
            )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    exception_types = config.year >= 2017
    cases = list(
        convention_cases("vectorcall", exception_types, reduced=reduced)
        if vectorcall
        else _template_cases(exception_types, reduced=reduced)
    )
    (root / "owners.hpp").write_text(OWNERS, encoding="utf-8")
    found = check_alias_replay(
        root,
        cc,
        f"-std={standard}",
        backend,
        [line for case in cases for line in case.before],
        [line for case in cases for line in case.after],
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
    parser.add_argument("--vectorcall", action="store_true")
    args = parser.parse_args()
    compiler = args.cc or ("clang++" if args.vectorcall else "g++")
    with tempfile.TemporaryDirectory(
        prefix="abiforge-specialization-vectorcall-"
    ) as directory:
        report = replay(
            Path(directory),
            compiler,
            args.std,
            args.backend,
            reduced=args.reduced,
            vectorcall=args.vectorcall,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
