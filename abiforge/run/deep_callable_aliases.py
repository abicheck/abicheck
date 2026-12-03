"""Compile single-prototype edits and selected joint edits in deep callable aliases."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_conventions_and_depth import Profile, callable_declarations
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

DEPTHS = (5, 8)
FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/deep_callable_single_edits.csv"
)


class Pair(NamedTuple):
    old: tuple[int, ...]
    new: tuple[int, ...]
    old_named: int
    new_named: int
    joint: bool = False


def _single_pair(
    depth: int, level: int, reverse: int, old_named: int, new_named: int
) -> Pair:
    default = (0,) * depth
    changed = tuple(int(index == level) for index in range(depth))
    old, new = (changed, default) if reverse else (default, changed)
    return Pair(old, new, old_named, new_named)


def _single_pairs(depth: int, *, reduced: bool) -> list[Pair]:
    if reduced:
        with FIXTURE.open(encoding="utf-8", newline="") as stream:
            rows = (tuple(map(int, record)) for record in csv.reader(stream))
            return [_single_pair(*row) for row in rows if row[0] == depth]
    edits = [(-1, 0), *product(range(depth), (0, 1))]
    return [
        _single_pair(depth, level, reverse, old_named, new_named)
        for (level, reverse), old_named, new_named in product(edits, (0, 1), (0, 1))
    ]


def _joint_pairs(depth: int) -> tuple[Pair, ...]:
    default = (0,) * depth
    all_changed = (1,) * depth
    odd = tuple(index % 2 for index in range(depth))
    even = tuple(1 - bit for bit in odd)
    return (
        Pair(default, all_changed, 0, 1, joint=True),
        Pair(all_changed, default, 1, 0, joint=True),
        Pair(odd, even, 0, 1, joint=True),
        Pair(odd, odd, 0, 1, joint=True),
    )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    exception_types = config.year >= 2017
    before: list[str] = []
    after: list[str] = []
    rows = []
    for depth in DEPTHS:
        profiles = (
            Profile("free_parameters", (False,) * (depth - 1), False),
            Profile(
                "mixed_member_slots",
                tuple(index % 2 == 0 for index in range(depth - 1)),
                True,
            ),
        )
        pairs = [*_single_pairs(depth, reduced=reduced), *_joint_pairs(depth)]
        for profile, (index, pair) in product(profiles, enumerate(pairs)):
            name = f"Alias_{depth}_{profile.name}_{index}"
            before.extend(
                callable_declarations(
                    name, profile, pair.old, pair.old_named, exception_types, 0
                )
            )
            after.extend(
                callable_declarations(
                    name, profile, pair.new, pair.new_named, exception_types, 0
                )
            )
            rows.append(
                dict(
                    alias=name,
                    depth=depth,
                    profile=profile.name,
                    joint=pair.joint,
                    expected=pair.old != pair.new,
                )
            )
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    found = check_alias_replay(
        root,
        cc,
        f"-std={standard}",
        backend,
        before,
        after,
        {row["alias"]: row["expected"] for row in rows},
    )
    for row in rows:
        row["found"] = row["alias"] in found
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        rows=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-deep-callables-") as directory:
        result = replay(
            Path(directory), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in result["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
