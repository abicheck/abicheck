"""Replay logical pack requirements on an explicit-object lambda alias."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_constraints import KEY, OTHER_KEY, SIBLING_KEY, State
from abiforge.model.lambda_pack_constraints import (
    BINARY_FOLD,
    CLIENT_PREAMBLE,
    CLIENTS,
    HEADS,
    MACRO_FOLD,
    NAMED_TYPE_CONSTRAINT,
    VALUE_CLIENTS,
    VALUE_PREAMBLE,
    expected_acceptance,
    header,
    value_header,
)
from abiforge.run.lambda_constraints import check_constraint_finding, check_transition
from abiforge.run.lambda_deduced_object import compile_clients
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_pack_constraints.csv"
)
MASKS = range(4)
LITERAL_TABLE = TABLE.with_name("lambda_value_pack_literals.csv")


@dataclass(frozen=True)
class Fixture:
    header: Callable[[State], str]
    preamble: str
    clients: tuple[str, ...]
    controls: tuple[tuple[str, str, int, bool], ...]


TYPE_PACK = Fixture(
    header,
    CLIENT_PREAMBLE,
    CLIENTS,
    (
        ("named", NAMED_TYPE_CONSTRAINT, 1, True),
        ("left-and", header((1, False), left=True), 1, True),
        ("left-or", header((2, False), left=True), 2, True),
        ("macro", MACRO_FOLD, 1, False),
        ("binary", BINARY_FOLD, 1, False),
    ),
)
VALUE_PACK = Fixture(
    value_header,
    VALUE_PREAMBLE,
    VALUE_CLIENTS,
    (
        ("left-and", value_header((1, False), left=True), 1, True),
        ("left-or", value_header((2, False), left=True), 2, True),
    ),
)


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    source: str,
    mask: int,
    *,
    observed: bool = True,
    fixture: Fixture = TYPE_PACK,
    literal: bool = True,
) -> tuple[AbiSnapshot, tuple[bool, ...], frozenset[str]]:
    api, library = build_release(root, cc, flag, source)
    results = compile_clients(
        root,
        cc,
        flag,
        fixture.preamble,
        fixture.clients,
        expected_acceptance(mask, literal=literal),
    )
    snapshot = inspect(library, api, backend, [flag])
    table = snapshot.cxx_concept_constraints
    if table is None:
        raise ValueError(f"{backend}: missing public constraint table")
    keys = {KEY, SIBLING_KEY, OTHER_KEY} if observed else {SIBLING_KEY, OTHER_KEY}
    if {key for key in table if key.startswith("lambda ")} != keys:
        raise ValueError(f"{backend}: unexpected lambda entries {table}")
    if table[OTHER_KEY] != "conj:" or not table[SIBLING_KEY].startswith("conj:"):
        raise ValueError(f"{backend}: unexpected control constraints {table}")
    if not observed:
        return snapshot, results, frozenset()
    marker, _, body = table[KEY].partition(":")
    atoms = frozenset(body.split(",")) if body else frozenset()
    if (
        marker != "conj"
        or len(atoms) != mask.bit_count()
        or any(len(atom) != 24 for atom in atoms)
    ):
        raise ValueError(
            f"{backend}: wrong pack constraint for {root.name}: {table[KEY]}"
        )
    if mask == 2 and literal and table[KEY] != table[SIBLING_KEY]:
        raise ValueError(f"{backend}: the same disjunction has different atoms")
    return snapshot, results, atoms


def _literal_controls(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    defaults: dict[int, AbiSnapshot],
    *,
    reduced: bool,
) -> dict[str, int]:
    with LITERAL_TABLE.open() as table:
        canonical = [int(line) for line in table]
    clients = range(len(VALUE_CLIENTS))
    selected = canonical if reduced else clients
    reference_count, selected_count = 0, 0
    for mask, baseline in defaults.items():
        releases = [
            build(
                root / f"literal-{mask}-{target}",
                cc,
                flag,
                backend,
                value_header((mask, False), literal=target),
                mask,
                fixture=VALUE_PACK,
                literal=bool(target),
            )
            for target in (0, 1)
        ]
        check_constraint_finding(
            backend, baseline, releases[1][0], None, "default vs literal 1"
        )
        for before, after in ((0, 1), (1, 0)):
            old, new = releases[before], releases[after]
            outcomes = list(zip(old[1], new[1], strict=True))
            compact = [outcomes[client] for client in canonical]
            if len(compact) != len(set(compact)) or set(compact) != set(outcomes):
                raise ValueError(
                    f"{backend}: fold {mask} literal outcomes differ from Lean"
                )
            check_constraint_finding(
                backend,
                old[0],
                new[0],
                "CONCEPT_CONSTRAINT_CHANGED",
                f"fold {mask} literal {before} -> {after}",
            )
            reference_count += len(clients)
            selected_count += len(selected)
    return {
        "literal_reference_scenarios": reference_count,
        "literal_executed_scenarios": selected_count,
    }


def replay(
    root: Path,
    cc: str,
    backend: str,
    edition: str,
    *,
    reduced: bool,
    fixture: Fixture = TYPE_PACK,
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, fixture.header((3, False)))
    states = tuple(product(MASKS, (False, True)))
    releases = {
        state: build(
            root / f"release-{i}",
            cc,
            flag,
            backend,
            fixture.header(state),
            state[0],
            fixture=fixture,
        )
        for i, state in enumerate(states)
    }
    conjunction, disjunction, both = (releases[mask, False][2] for mask in (1, 2, 3))
    if conjunction & disjunction or both != conjunction | disjunction:
        raise ValueError(f"{backend}: fold operators must retain distinct atoms")

    with TABLE.open() as schedule:
        canonical = [
            ((old, False), (new, False), client)
            for old, new, client in (map(int, row) for row in csv.reader(schedule))
        ]
    reference = list(product(states, states, range(len(fixture.clients))))

    def observe(row: tuple[State, State, int]) -> tuple[int, int, bool, bool]:
        old, new, client = row
        return old[0], new[0], releases[old][1][client], releases[new][1][client]

    projection = [observe(row) for row in canonical]
    if len(projection) != len(set(projection)) or set(projection) != {
        observe(row) for row in reference
    }:
        raise ValueError("compiler outcomes differ from the Lean projection")
    selected = canonical if reduced else reference
    pairs = {(old, new) for old, new, _ in selected}
    for old, new in sorted(pairs):
        check_transition(backend, releases[old][0], releases[new][0], old[0], new[0])

    for mask in MASKS:
        plain, alternate = releases[mask, False][0], releases[mask, True][0]
        check_transition(backend, plain, alternate, mask, mask)
        check_transition(backend, alternate, plain, mask, mask)
    for label, source, mask, recorded in fixture.controls:
        control, _, atoms = build(
            root / label,
            cc,
            flag,
            backend,
            source,
            mask,
            observed=recorded,
            fixture=fixture,
        )
        baseline, _, expected_atoms = releases[mask, False]
        if recorded and atoms != expected_atoms:
            raise ValueError(
                f"{backend}: different atoms for equivalent fold spelling {label}"
            )
        check_transition(backend, baseline, control, mask, mask)
        check_transition(backend, control, baseline, mask, mask)

    receipt: dict[str, object] = {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projection,
    }
    if fixture is VALUE_PACK:
        defaults = {mask: releases[mask, False][0] for mask in (1, 2)}
        receipt.update(
            _literal_controls(root, cc, flag, backend, defaults, reduced=reduced)
        )
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--value-pack", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            args.std,
            reduced=args.reduced,
            fixture=VALUE_PACK if args.value_pack else TYPE_PACK,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
