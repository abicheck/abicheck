"""Replay nested callable aliases beside ordinary C++ pointer and reference parameters."""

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
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

FIXTURES = Path(__file__).resolve().parents[2] / "formal/fixtures"


class SiblingProfile(NamedTuple):
    name: str
    types: tuple[str, str]
    distinct: bool = True


PROFILES = (
    SiblingProfile("lvalue", ("int &", "const int &")),
    SiblingProfile("rvalue", ("int &&", "const int &&")),
    SiblingProfile("reference_category", ("const int &", "const int &&")),
    SiblingProfile("pointee_cv", ("int *", "const int *")),
    SiblingProfile("pointer_reference", ("const int *&", "int *const &")),
    SiblingProfile("parameter_cv", ("int *", "int *const"), distinct=False),
)


class State(NamedTuple):
    sibling: int
    callback: int
    named: int


def callable_state_pairs(reduced: bool, *, distinct: bool) -> list[tuple[State, State]]:
    if reduced:
        filename = (
            "nested_callable_aliases.csv"
            if distinct
            else "callable_sibling_erased_cv.csv"
        )
        with (FIXTURES / filename).open(encoding="utf-8", newline="") as stream:
            return [
                (State(*row[:3]), State(*row[3:]))
                for row in (tuple(map(int, record)) for record in csv.reader(stream))
            ]
    states = [State(*values) for values in product((0, 1), repeat=3)]
    return list(product(states, repeat=2))


def _declarations(
    name: str,
    profile: SiblingProfile,
    returns_callback: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, str, str]:
    sibling_name = f"Sibling_{name}"
    callback_name = f"Callback_{name}"
    sibling_type = profile.types[state.sibling]
    sibling = sibling_name if state.named else sibling_type
    pointer, receiver = ("(Owner::*)", " const &") if member else ("(*)", "")
    if exception_types:
        parameter = "char"
        inner_exception = " noexcept" if state.callback else ""
        outer_exception = " noexcept"
    else:
        parameter = ("char", "long")[state.callback]
        inner_exception = ""
        outer_exception = ""
    nested = f"int {pointer}({parameter}){receiver}{inner_exception}"
    target = (
        f"auto {pointer}({sibling}){receiver}{outer_exception} -> {callback_name}"
        if returns_callback
        else f"void {pointer}({sibling}, {callback_name}){receiver}{outer_exception}"
    )
    return (
        f"using {sibling_name} = {sibling_type};",
        f"using {callback_name} = {nested};",
        f"using {name} = {target};",
    )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    flag = f"-std={standard}"
    exception_types = config.year >= 2017
    rows = []
    before: list[str] = []
    after: list[str] = []
    expected: dict[str, bool] = {}
    for profile, returns_callback, member in product(
        PROFILES, (False, True), (False, True)
    ):
        for index, (old, new) in enumerate(
            callable_state_pairs(reduced, distinct=profile.distinct)
        ):
            name = f"Alias_{profile.name}_{int(returns_callback)}_{int(member)}_{index}"
            before.extend(
                _declarations(
                    name, profile, returns_callback, member, exception_types, old
                )
            )
            after.extend(
                _declarations(
                    name, profile, returns_callback, member, exception_types, new
                )
            )
            expected[name] = old.callback != new.callback or (
                profile.distinct and old.sibling != new.sibling
            )
            rows.append(
                dict(
                    alias=name,
                    profile=profile.name,
                    old=old,
                    new=new,
                    expected=expected[name],
                )
            )
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    changed = check_alias_replay(root, cc, flag, backend, before, after, expected)
    for row in rows:
        row["found"] = row["alias"] in changed
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=64,
        scheduled_pairs_per_profile={
            profile.name: len(callable_state_pairs(reduced, distinct=profile.distinct))
            for profile in PROFILES
        },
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
    with tempfile.TemporaryDirectory(prefix="abiforge-callable-siblings-") as work:
        report = replay(
            Path(work), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit(
            "Callable sibling types disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
