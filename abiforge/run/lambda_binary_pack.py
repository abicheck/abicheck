"""Replay observed constraints and compiler acceptance for logical binary folds."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_binary_pack import (
    CLIENT_PREAMBLE,
    CLIENTS,
    ESCAPE_CLIENT,
    FORMS,
    HEADS,
    expected_acceptance,
    header,
    literal_acceptance,
    literal_header,
)
from abiforge.model.lambda_constraints import KEY, OTHER_KEY, SIBLING_KEY, State
from abiforge.run.lambda_constraints import check_constraint_finding
from abiforge.run.lambda_deduced_object import compile_clients
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_binary_pack.csv"
CHANGED = "CONCEPT_CONSTRAINT_CHANGED"


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    source: str,
    acceptance: tuple[bool, ...],
    *,
    escape: bool = False,
) -> tuple[AbiSnapshot, tuple[bool, ...], str]:
    api, library = build_release(root, cc, flag, source)
    clients = (*CLIENTS, ESCAPE_CLIENT) if escape else CLIENTS
    expected = (*acceptance, True) if escape else acceptance
    results = compile_clients(root, cc, flag, CLIENT_PREAMBLE, clients, expected)
    snapshot = inspect(library, api, backend, [flag])
    table = snapshot.cxx_concept_constraints
    if table is None or {key for key in table if key.startswith("lambda ")} != {
        KEY,
        SIBLING_KEY,
        OTHER_KEY,
    }:
        raise ValueError(f"{backend}: missing named fold constraints in {table}")
    prefix, _, atom = table[KEY].partition(":")
    if prefix != "conj" or len(atom) != 24 or table[OTHER_KEY] != "conj:":
        raise ValueError(f"{backend}: wrong fold constraint in {table}")
    return snapshot, results[: len(CLIENTS)], atom


def _check_controls(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    right: dict[int, AbiSnapshot],
) -> None:
    for form, snapshot in right.items():
        left, _, _ = build(
            root / f"left-{form}",
            cc,
            flag,
            backend,
            header((form, False), left=True),
            expected_acceptance(form),
        )
        check_constraint_finding(
            backend, snapshot, left, CHANGED, f"left vs right {form}"
        )

    for operator in ("&&", "||"):
        label = "and" if operator == "&&" else "or"
        releases = {}
        for seed, name in ((False, "false"), (True, "true"), (None, "unary")):
            snapshot, _, _ = build(
                root / f"{label}-{name}",
                cc,
                flag,
                backend,
                literal_header(operator, seed),
                literal_acceptance(operator, seed),
                escape=True,
            )
            releases[seed] = snapshot
        check_constraint_finding(
            backend, releases[False], releases[True], CHANGED, f"{label} false -> true"
        )
        check_constraint_finding(
            backend, releases[True], releases[False], CHANGED, f"{label} true -> false"
        )
        check_constraint_finding(
            backend,
            releases[None],
            releases[operator == "&&"],
            CHANGED,
            f"{label} unary vs neutral initializer",
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, header((0, False)))
    states = tuple(product(range(len(FORMS)), (False, True)))
    releases = {
        state: build(
            root / f"release-{i}",
            cc,
            flag,
            backend,
            header(state),
            expected_acceptance(state[0]),
        )
        for i, state in enumerate(states)
    }
    primary_atoms = set()
    for form in range(len(FORMS)):
        plain, alternate = releases[form, False], releases[form, True]
        if plain[2] != alternate[2]:
            raise ValueError(
                f"{backend}: fold atom changes with the requires-clause position"
            )
        primary_atoms.add(plain[2])
    if len(primary_atoms) != len(FORMS):
        raise ValueError(
            f"{backend}: fold operators or initializer expressions collapsed"
        )
    with TABLE.open() as source:
        canonical = [
            ((old, False), (new, False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, range(len(CLIENTS))))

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
        check_constraint_finding(
            backend,
            releases[old][0],
            releases[new][0],
            None if old[0] == new[0] else CHANGED,
            f"{old} -> {new}",
        )
    for form in range(len(FORMS)):
        check_constraint_finding(
            backend,
            releases[form, False][0],
            releases[form, True][0],
            None,
            f"{form} equivalent clause placement",
        )
    _check_controls(
        root,
        cc,
        flag,
        backend,
        {form: releases[form, False][0] for form in range(len(FORMS))},
    )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projection,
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
