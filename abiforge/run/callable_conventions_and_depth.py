"""Check x86-64 Linux C++ callable conventions and four prototype levels."""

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
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

FIXTURES = Path(__file__).resolve().parents[2] / "formal/fixtures"
CONVENTIONS = ("", "__attribute__((sysv_abi)) ", "__attribute__((ms_abi)) ")


class Profile(NamedTuple):
    name: str
    results: tuple[bool, ...]
    member: bool


DEPTH_PROFILES = (
    Profile("depth_free_parameters", (False, False, False), False),
    Profile("depth_member_returns", (True, False, True), True),
)
CONVENTION_PROFILES = (
    Profile("convention_free_parameter", (False,), False),
    Profile("convention_member_return", (True,), True),
    Profile("convention_four_levels", DEPTH_PROFILES[0].results, False),
    Profile("convention_member_four_levels", DEPTH_PROFILES[1].results, True),
)


class Case(NamedTuple):
    name: str
    profile: str
    before: tuple[str, ...]
    after: tuple[str, ...]
    changed: bool


def _pairs(
    axes: tuple[tuple[int, ...], ...],
    fixture: str,
    *,
    reduced: bool,
) -> Iterator[tuple[tuple[int, ...], tuple[int, ...]]]:
    if reduced:
        with (FIXTURES / fixture).open(encoding="utf-8", newline="") as stream:
            for record in csv.reader(stream):
                row = tuple(map(int, record))
                yield row[: len(axes)], row[len(axes) :]
    else:
        yield from product(product(*axes), repeat=2)


def _prototype_state(exception_types: bool, state: int) -> tuple[str, str]:
    if exception_types:
        return "char", " noexcept" if state else ""
    return ("char", "long")[state], ""


def callable_declarations(
    name: str,
    profile: Profile,
    bits: tuple[int, ...],
    named: int,
    exception_types: bool,
    convention: int,
) -> tuple[str, ...]:
    pointer, receiver = ("Owner::*", " const &") if profile.member else ("*", "")
    arg, exception = _prototype_state(exception_types, bits[-1])
    leaf = f"int ({CONVENTIONS[convention]}{pointer})({arg}){receiver}{exception}"
    leaf_name = f"Leaf_{name}"
    declarations = [f"using {leaf_name} = {leaf};"]
    child = leaf_name if named else leaf
    for level, (it_returns, state) in reversed(
        list(enumerate(zip(profile.results, bits[:-1], strict=True)))
    ):
        arg, exception = _prototype_state(exception_types, state)
        suffix = receiver + exception
        target = (
            f"auto ({pointer})({arg}){suffix} -> {child}"
            if it_returns
            else f"void ({pointer})({arg}, {child}){suffix}"
        )
        child = f"Layer{level}_{name}" if level else name
        declarations.append(f"using {child} = {target};")
    return tuple(declarations)


def _cases(exception_types: bool, *, reduced: bool) -> Iterator[Case]:
    bit = (0, 1)
    depth_pairs = list(_pairs((bit,) * 5, "four_callable_levels.csv", reduced=reduced))
    for profile, (index, (old, new)) in product(DEPTH_PROFILES, enumerate(depth_pairs)):
        name = f"Alias_{profile.name}_{index}"
        yield Case(
            name,
            profile.name,
            callable_declarations(name, profile, old[:-1], old[-1], exception_types, 0),
            callable_declarations(name, profile, new[:-1], new[-1], exception_types, 0),
            old[:-1] != new[:-1],
        )
    convention_pairs = list(
        _pairs(((0, 1, 2), bit, bit), "callable_conventions.csv", reduced=reduced)
    )
    for profile, (index, (old, new)) in product(
        CONVENTION_PROFILES, enumerate(convention_pairs)
    ):
        name = f"Alias_{profile.name}_{index}"
        parents = (0,) * len(profile.results)
        yield Case(
            name,
            profile.name,
            callable_declarations(
                name, profile, (*parents, old[1]), old[2], exception_types, old[0]
            ),
            callable_declarations(
                name, profile, (*parents, new[1]), new[2], exception_types, new[0]
            ),
            (old[0] == 2, old[1]) != (new[0] == 2, new[1]),
        )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    target = run([cc, "-dumpmachine"], root).stdout.strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(
            f"calling convention replay requires an x86-64 Linux compiler target, got {target}"
        )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    cases = list(_cases(config.year >= 2017, reduced=reduced))
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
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
        target=target,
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
    with tempfile.TemporaryDirectory(prefix="abiforge-convention-depth-") as directory:
        result = replay(
            Path(directory), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in result["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
