"""Compare compiler-resolved types through one or two C++ callable alias links."""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import ALIAS_FINDINGS, EDITIONS, _build
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

SCHEDULE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/callable_alias_chains.csv"
)


class State(NamedTuple):
    terminal: int
    intermediate_typedef: int
    indirect: int


@dataclass(frozen=True)
class Case:
    name: str
    member: bool
    use_typedef: bool
    old: State
    new: State

    @property
    def aliases(self) -> tuple[str, str, str]:
        return f"Root_{self.name}", f"Middle_{self.name}", f"Outer_{self.name}"

    @property
    def type_changed(self) -> bool:
        return self.old.terminal != self.new.terminal

    def declarations(self, state: State) -> list[str]:
        root, middle, outer = self.aliases
        if self.member:
            target = (
                "int (Owner::*)(int) &&" if state.terminal else "int (Owner::*)(int) &"
            )
        else:
            target = "int (*)(int) noexcept" if state.terminal else "int (*)(int)"
        return [
            f"using {root} = {target};",
            _alias(middle, root, typedef=bool(state.intermediate_typedef)),
            _alias(outer, middle if state.indirect else root, typedef=self.use_typedef),
        ]


def _alias(name: str, target: str, *, typedef: bool) -> str:
    return f"typedef {target} {name};" if typedef else f"using {name} = {target};"


def _scheduled_pairs(reduced: bool) -> list[tuple[State, State]]:
    if reduced:
        with SCHEDULE.open(encoding="utf-8", newline="") as stream:
            return [
                (State(*row[:3]), State(*row[3:]))
                for row in (
                    [int(value) for value in record] for record in csv.reader(stream)
                )
            ]
    states = [State(*bits) for bits in itertools.product((0, 1), repeat=3)]
    return list(itertools.product(states, repeat=2))


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    flag = f"-std={standard}"
    pairs = _scheduled_pairs(reduced)
    pointer_kinds = (True, False) if config.year >= 2017 else (True,)
    cases = [
        Case(f"{int(member)}_{int(use_typedef)}_{index}", member, use_typedef, old, new)
        for member, use_typedef, (index, (old, new)) in itertools.product(
            pointer_kinds, (False, True), enumerate(pairs)
        )
    ]
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    control = "using ControlRoot = int (Owner::*)(int) &;"
    old = _build(
        root / "old",
        cc,
        flag,
        [
            control,
            "using ControlAlias = int (Owner::*)(int) &;",
            *(line for case in cases for line in case.declarations(case.old)),
        ],
    )
    new = _build(
        root / "new",
        cc,
        flag,
        [
            control,
            "using ControlAlias = ControlRoot;",
            *(line for case in cases for line in case.declarations(case.new)),
        ],
    )
    client = [
        '#include "owners.hpp"',
        'namespace before {\n#include "old/api.hpp"\n}',
        'namespace after {\n#include "new/api.hpp"\n}',
        'static_assert(__is_same(before::ControlAlias, after::ControlAlias), "ControlAlias");',
    ]
    client.extend(
        f"static_assert(__is_same(before::{name}, after::{name}) == "
        f'{str(not case.type_changed).lower()}, "{name}");'
        for case in cases
        for name in case.aliases
    )
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "\n".join(client),
    )

    snapshots = [inspect(*release, backend, [flag]) for release in (old, new)]
    if any(not snap.from_headers or snap.ast_producer != backend for snap in snapshots):
        raise ValueError(f"{backend} header evidence unavailable")
    judgement = CHECKER.judge(*snapshots)
    changes = judgement.findings
    if judgement.verdict == "REFUSED":
        raise ValueError("abicheck refused the comparison")
    changed = {
        change.symbol for change in changes if change.kind == "TYPEDEF_BASE_CHANGED"
    }
    controls = sorted(
        change.kind
        for change in changes
        if change.symbol == "ControlAlias" and change.kind in ALIAS_FINDINGS
    )
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=64,
        scheduled_pairs_per_profile=len(pairs),
        controls=controls,
        rows=[
            dict(
                aliases=case.aliases,
                old=case.old,
                new=case.new,
                compiler_type_changed=case.type_changed,
                mismatches=[
                    name
                    for name in case.aliases
                    if (name in changed) != case.type_changed
                ],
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
    with tempfile.TemporaryDirectory(prefix="abiforge-alias-chains-") as work:
        report = replay(
            Path(work), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if report["controls"] or any(row["mismatches"] for row in report["rows"]):
        raise SystemExit("Callable alias chains disagree with the compiler type oracle")


if __name__ == "__main__":
    main()
