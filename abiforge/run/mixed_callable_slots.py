"""Compare ordinary and nested callable types in one fixed prototype slot."""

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

SCHEDULE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/mixed_callable_slots.csv"
)
SLOT_TYPES = (
    "int",
    "SlotCode",
    "SlotValue",
    "int (*)(char)",
    "int (*)(char) noexcept",
    "int (Owner::*)(char) const &",
    "int (Owner::*)(char) const & noexcept",
)


class State(NamedTuple):
    slot_type: int
    named: int


def _pairs(reduced: bool) -> list[tuple[State, State]]:
    if reduced:
        with SCHEDULE.open(encoding="utf-8", newline="") as stream:
            return [
                (State(*row[:2]), State(*row[2:]))
                for row in (tuple(map(int, record)) for record in csv.reader(stream))
            ]
    states = [State(*values) for values in product(range(len(SLOT_TYPES)), (0, 1))]
    return list(product(states, repeat=2))


def _declarations(
    name: str, returns_slot: bool, member_outer: bool, state: State
) -> tuple[str, str]:
    alias = f"Slot_{name}"
    slot_type = SLOT_TYPES[state.slot_type]
    slot = alias if state.named else slot_type
    declarator, receiver = ("(Owner::*)", " const &") if member_outer else ("(*)", "")
    target = (
        f"auto {declarator}(short){receiver} noexcept -> {slot}"
        if returns_slot
        else f"void {declarator}(short, {slot}, double){receiver} noexcept"
    )
    return f"using {alias} = {slot_type};", f"using {name} = {target};"


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if config.year < 2017 or standard is None:
        raise ValueError(
            f"callable slot transitions require C++17 or newer, got {cc} {edition}"
        )
    flag = f"-std={standard}"
    pairs = _pairs(reduced)
    rows = []
    before: list[str] = []
    after: list[str] = []
    expected: dict[str, bool] = {}
    for returns_slot, member_outer, (index, (old, new)) in product(
        (False, True), (False, True), enumerate(pairs)
    ):
        name = f"Alias_{int(returns_slot)}_{int(member_outer)}_{index}"
        before.extend(_declarations(name, returns_slot, member_outer, old))
        after.extend(_declarations(name, returns_slot, member_outer, new))
        expected[name] = old.slot_type != new.slot_type
        rows.append(dict(alias=name, old=old, new=new, expected=expected[name]))
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\nenum class SlotCode { sample };\nstruct SlotValue {};\n",
        encoding="utf-8",
    )
    changed = check_alias_replay(root, cc, flag, backend, before, after, expected)
    for row in rows:
        row["found"] = row["alias"] in changed
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=(2 * len(SLOT_TYPES)) ** 2,
        scheduled_pairs_per_profile=len(pairs),
        rows=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS[2:], default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-mixed-callable-slots-") as work:
        report = replay(
            Path(work), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit(
            "Callable slot transitions disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
