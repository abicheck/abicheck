"""Replay outer and inner exception states for one nested callable pointer."""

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
from abiforge.run.callable_aliases import EDITIONS, _build
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

SCHEDULE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/nested_callable_aliases.csv"
)


class State(NamedTuple):
    outer: int
    inner: int
    named: int


@dataclass(frozen=True)
class Case:
    name: str
    returns_callback: bool
    member_callback: bool
    member_outer: bool
    old: State
    new: State

    def declarations(self, state: State) -> tuple[str, ...]:
        outer = f"Outer_{self.name}"
        inner = f"Inner_{self.name}"
        callback = f"Callback_{self.name}"
        pointer = (
            "int (Owner::*)(int) const &" if self.member_callback else "int (*)(int)"
        )
        inner_type = f"{pointer} noexcept({inner})"
        slot = callback if state.named else inner_type
        declarator, receiver = (
            ("(Owner::*)", " const &") if self.member_outer else ("(*)", "")
        )
        target = (
            f"auto {declarator}(short){receiver} noexcept({outer}) -> {slot}"
            if self.returns_callback
            else f"void {declarator}(short, {slot}, double){receiver} noexcept({outer})"
        )
        return (
            f"constexpr bool {outer} = {state.outer};",
            f"constexpr bool {inner} = {state.inner};",
            f"using {callback} = {inner_type};",
            f"using {self.name} = {target};",
        )

    @property
    def changed(self) -> bool:
        return self.old[:2] != self.new[:2]


def _pairs(reduced: bool) -> list[tuple[State, State]]:
    if reduced:
        with SCHEDULE.open(encoding="utf-8", newline="") as stream:
            return [
                (State(*row[:3]), State(*row[3:]))
                for row in (tuple(map(int, record)) for record in csv.reader(stream))
            ]
    states = [State(*bits) for bits in itertools.product((0, 1), repeat=3)]
    return list(itertools.product(states, repeat=2))


def check_alias_replay(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    before: list[str],
    after: list[str],
    expected: dict[str, bool],
    *,
    castxml_compiler: str | None = None,
) -> set[str]:
    """Compile both operands and check the expected type relation on the consumer."""
    old = _build(root / "old", cc, flag, before)
    new = _build(root / "new", cc, flag, after)
    client = [
        '#include "owners.hpp"',
        'namespace before {\n#include "old/api.hpp"\n}',
        'namespace after {\n#include "new/api.hpp"\n}',
    ]
    client.extend(
        f"static_assert(__is_same(before::{name}, after::{name}) == "
        f'{str(not changed).lower()}, "{name}");'
        for name, changed in expected.items()
    )
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "\n".join(client),
    )
    snapshots = [
        inspect(*release, backend, [flag], castxml_compiler=castxml_compiler)
        for release in (old, new)
    ]
    if any(not snap.from_headers or snap.ast_producer != backend for snap in snapshots):
        raise ValueError(f"{backend} header evidence unavailable")
    judgement = CHECKER.judge(*snapshots)
    findings = judgement.findings
    if judgement.verdict == "REFUSED":
        raise ValueError("abicheck refused the comparison")
    return {
        change.symbol for change in findings if change.kind == "TYPEDEF_BASE_CHANGED"
    }


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if config.year < 2017 or standard is None:
        raise ValueError(
            f"nested exception types require C++17 or newer, got {cc} {edition}"
        )
    flag = f"-std={standard}"
    pairs = _pairs(reduced)
    cases = [
        Case(
            f"Alias_{int(result)}_{int(inner)}_{int(outer)}_{index}",
            result,
            inner,
            outer,
            old,
            new,
        )
        for result, inner, outer, (index, (old, new)) in itertools.product(
            (False, True), (False, True), (False, True), enumerate(pairs)
        )
    ]
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    changed = check_alias_replay(
        root,
        cc,
        flag,
        backend,
        [line for case in cases for line in case.declarations(case.old)],
        [line for case in cases for line in case.declarations(case.new)],
        {case.name: case.changed for case in cases},
    )
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=64,
        scheduled_pairs_per_profile=len(pairs),
        rows=[
            dict(
                alias=case.name,
                old=case.old,
                new=case.new,
                expected=case.changed,
                found=case.name in changed,
            )
            for case in cases
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS[2:], default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-nested-callables-") as work:
        report = replay(
            Path(work), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit(
            "Nested callable aliases disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
