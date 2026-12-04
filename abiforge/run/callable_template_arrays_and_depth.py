"""Replay array alias templates and three levels of C++ callable types."""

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
from abiforge.run.callable_sibling_indirections import State, callable_state_pairs
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

DEPTH_FIXTURE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/three_callable_levels.csv"
)
OWNERS = """#pragma once
struct Owner {};
template<unsigned N> using ApiArray = int[N];
template<unsigned M, unsigned N> using ApiMatrix = int[M][N];
template<class T> using ApiBlock = T[3];
"""


class ArrayProfile(NamedTuple):
    name: str
    written: tuple[str, str]
    specialized: tuple[str, str]
    distinct: bool = True


ARRAY_PROFILES = (
    ArrayProfile(
        "template_array_ref",
        ("int (&)[3]", "int (&)[4]"),
        ("ApiArray<3>&", "ApiArray<4>&"),
    ),
    ArrayProfile(
        "template_matrix_pointer",
        ("int (*)[2][3]", "int (*)[3][2]"),
        ("ApiMatrix<2, 3>*", "ApiMatrix<3, 2>*"),
    ),
    ArrayProfile(
        "template_element_cv",
        ("const int *(&)[3]", "int *const (&)[3]"),
        ("ApiBlock<const int *>&", "ApiBlock<int *const>&"),
    ),
    ArrayProfile(
        "template_decayed_extent",
        ("int[3]", "int[4]"),
        ("ApiArray<3>", "ApiArray<4>"),
        distinct=False,
    ),
)


class DepthState(NamedTuple):
    outer: int
    middle: int
    leaf: int
    named: int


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


def _pointer(member: bool) -> tuple[str, str]:
    return ("(Owner::*)", " const &") if member else ("(*)", "")


def _array_declarations(
    name: str,
    profile: ArrayProfile,
    returns_slot: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, ...]:
    slot_name, callback = f"Slot_{name}", f"Callback_{name}"
    pointer, receiver = _pointer(member)
    argument, suffix = _prototype_state(exception_types, state.callback)
    slot = slot_name if state.named else profile.written[state.sibling]
    outer = (
        f"auto {pointer}({callback}){receiver} -> {slot}"
        if returns_slot
        else (f"void {pointer}({callback}, {slot}){receiver}")
    )
    return (
        f"using {slot_name} = {profile.specialized[state.sibling]};",
        f"using {callback} = int {pointer}({argument}){receiver}{suffix};",
        f"using {name} = {outer};",
    )


def _array_cases(exception_types: bool, *, reduced: bool) -> Iterator[Case]:
    for profile in ARRAY_PROFILES:
        pairs = callable_state_pairs(reduced, distinct=profile.distinct)
        placements = (False, True) if profile.distinct else (False,)
        for returns_slot, member, (index, (old, new)) in product(
            placements, (False, True), enumerate(pairs)
        ):
            name = f"Alias_{profile.name}_{int(returns_slot)}_{int(member)}_{index}"
            yield Case(
                name,
                profile.name,
                _array_declarations(
                    name, profile, returns_slot, member, exception_types, old
                ),
                _array_declarations(
                    name, profile, returns_slot, member, exception_types, new
                ),
                old.callback != new.callback
                or (profile.distinct and old.sibling != new.sibling),
            )


def _depth_pairs(reduced: bool) -> list[tuple[DepthState, DepthState]]:
    if reduced:
        with DEPTH_FIXTURE.open(encoding="utf-8", newline="") as stream:
            return [
                (DepthState(*row[:4]), DepthState(*row[4:]))
                for row in (tuple(map(int, record)) for record in csv.reader(stream))
            ]
    states = [DepthState(*values) for values in product((0, 1), repeat=4)]
    return list(product(states, repeat=2))


def _depth_declarations(
    name: str,
    outer_return: bool,
    middle_return: bool,
    member: bool,
    exception_types: bool,
    state: DepthState,
) -> tuple[str, ...]:
    leaf_name, middle_name = f"Leaf_{name}", f"Middle_{name}"
    pointer, receiver = _pointer(member)
    leaf_argument, leaf_suffix = _prototype_state(exception_types, state.leaf)
    middle_argument, middle_suffix = _prototype_state(exception_types, state.middle)
    outer_argument, outer_suffix = _prototype_state(exception_types, state.outer)
    leaf = f"int {pointer}({leaf_argument}){receiver}{leaf_suffix}"
    leaf_slot = leaf_name if state.named else leaf
    middle = (
        f"auto {pointer}({middle_argument}){receiver}{middle_suffix} -> {leaf_slot}"
        if middle_return
        else f"int {pointer}({middle_argument}, {leaf_slot}){receiver}{middle_suffix}"
    )
    outer = (
        f"auto {pointer}({outer_argument}){receiver}{outer_suffix} -> {middle_name}"
        if outer_return
        else f"void {pointer}({outer_argument}, {middle_name}){receiver}{outer_suffix}"
    )
    return (
        f"using {leaf_name} = {leaf};",
        f"using {middle_name} = {middle};",
        f"using {name} = {outer};",
    )


def _depth_cases(exception_types: bool, *, reduced: bool) -> Iterator[Case]:
    for outer_return, middle_return, member, (index, (old, new)) in product(
        (False, True), (False, True), (False, True), enumerate(_depth_pairs(reduced))
    ):
        name = f"Alias_depth_{int(outer_return)}_{int(middle_return)}_{int(member)}_{index}"
        yield Case(
            name,
            "three_levels",
            _depth_declarations(
                name, outer_return, middle_return, member, exception_types, old
            ),
            _depth_declarations(
                name, outer_return, middle_return, member, exception_types, new
            ),
            old[:3] != new[:3],
        )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    exception_types = config.year >= 2017
    cases = [
        *_array_cases(exception_types, reduced=reduced),
        *_depth_cases(exception_types, reduced=reduced),
    ]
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
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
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
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-template-depth-") as directory:
        result = replay(
            Path(directory), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in result["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
