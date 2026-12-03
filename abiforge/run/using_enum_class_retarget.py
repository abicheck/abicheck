"""Replay class-scope enumerator type changes across two access levels."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.using_enum import MEMBERS, RETARGET_ACCESS, TARGETS
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS
from abiforge.run.using_enum_retarget import build

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/using_enum_class_retarget.csv"
)
State = tuple[str, int, int]


def _check(
    before: tuple[AbiSnapshot, dict[str, int]],
    after: tuple[AbiSnapshot, dict[str, int]],
    old_access: str,
    new_access: str,
) -> None:
    old_snap, old_owners = before
    new_snap, new_owners = after
    # Derived clients can still name both imports. Unrelated clients also
    # lose the public spelling when the new declaration is protected.
    narrowed = (old_access, new_access) == ("public", "protected")
    expected = [
        (
            "CONSTANT_CHANGED",
            f"api::Port::{name}",
            f"{old_access} api::{TARGETS[old_owners[name]]}::{name}",
            f"{new_access} api::{TARGETS[new_owners[name]]}::{name}",
        )
        for name in MEMBERS
        if narrowed or old_owners[name] != new_owners[name]
    ]
    judgement = CHECKER.judge(old_snap, new_snap)
    verdict, findings = judgement.verdict, judgement.findings
    actual = [(f.kind, f.symbol, f.old_value, f.new_value) for f in findings]
    if sorted(actual) != sorted(expected) or verdict != (
        "API_BREAK" if expected else "NO_CHANGE"
    ):
        raise ValueError(
            f"{old_access} to {new_access}: {verdict} {actual}, expected {expected}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    states = tuple(product(RETARGET_ACCESS, range(len(TARGETS)), range(2)))
    releases = {
        (access, owner, spelling): build(
            root / f"{access}-{owner}-{spelling}",
            cc,
            flag,
            backend,
            owner,
            spelling,
            access=access,
        )
        for access, owner, spelling in states
    }
    names = tuple(MEMBERS)
    with TABLE.open() as source:
        canonical = [
            (names[name], (RETARGET_ACCESS[a], old, 0), (RETARGET_ACCESS[b], new, 0))
            for a, b, name, old, new in (map(int, row) for row in csv.reader(source))
        ]
    reference = tuple(product(names, states, states))
    selected = canonical if reduced else reference
    pairs = sorted({(old, new) for _, old, new in selected})
    for old, new in pairs:
        _check(releases[old], releases[new], old[0], new[0])

    def observe(row: tuple[str, State, State]) -> tuple[str, str, str, int, int]:
        name, old, new = row
        return old[0], new[0], name, releases[old][1][name], releases[new][1][name]

    owners = range(len(TARGETS))
    required = set(product(RETARGET_ACCESS, RETARGET_ACCESS, names, owners, owners))
    compact_rows = [observe(row) for row in canonical]
    if len(compact_rows) != len(required) or set(compact_rows) != required:
        raise ValueError("the compact class schedule differs from the Lean projection")
    if {observe(row) for row in selected} != required:
        raise ValueError(
            "the replay did not cover every projected class access and type pair"
        )

    mixed = build(root / "mixed", cc, flag, backend, 0, 0, mixed=True, access="public")
    _check(releases["public", 0, 0], mixed, "public", "public")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": compact_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
