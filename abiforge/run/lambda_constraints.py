"""Replay associated constraints on a direct explicit-object lambda alias."""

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

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_constraints import (
    ALIAS,
    CLIENT_PREAMBLE,
    CLIENTS,
    CONCEPTS,
    HEADS,
    KEY,
    MIXED_CONCEPTS,
    MIXED_PARAMETER_CLIENTS,
    MIXED_PARAMETER_PREAMBLE,
    OTHER_KEY,
    SIBLING_KEY,
    TWO_PARAMETER_CLIENTS,
    TWO_PARAMETER_PREAMBLE,
    TYPE_CONSTRAINT_HEADERS,
    State,
    accepts,
    header,
    mixed_literal_header,
    mixed_parameter_header,
    mixed_type_constraint_header,
    requirements,
    two_parameter_header,
    two_parameter_type_constraint_header,
    type_constraint_header,
)
from abiforge.run.lambda_deduced_object import compile_clients
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_constraints.csv"
MASKS = range(len(CLIENTS))
CONSTRAINT_KINDS = {
    "CONCEPT_TIGHTENED",
    "CONCEPT_CONSTRAINT_CHANGED",
    "CONCEPT_REMOVED",
}


@dataclass(frozen=True)
class Fixture:
    header: Callable[[State], str]
    preamble: str
    clients: tuple[str, ...]
    concepts: tuple[str, ...]
    sibling_concept: str
    controls: tuple[tuple[int, str], ...]


SINGLE_PARAMETER = Fixture(
    header,
    CLIENT_PREAMBLE,
    CLIENTS,
    CONCEPTS,
    "HasB",
    tuple((1, type_constraint_header(i)) for i in range(len(TYPE_CONSTRAINT_HEADERS))),
)
TWO_PARAMETERS = Fixture(
    two_parameter_header,
    TWO_PARAMETER_PREAMBLE,
    TWO_PARAMETER_CLIENTS,
    ("HasA", "HasA"),
    "HasA",
    tuple(
        (mask, two_parameter_type_constraint_header(mask, abbreviated))
        for mask, abbreviated in product(
            range(1, len(TWO_PARAMETER_CLIENTS)), (False, True)
        )
    ),
)
MIXED_PARAMETERS = Fixture(
    mixed_parameter_header,
    MIXED_PARAMETER_PREAMBLE,
    MIXED_PARAMETER_CLIENTS,
    MIXED_CONCEPTS,
    "Enabled",
    ((1, mixed_type_constraint_header(False)), (3, mixed_type_constraint_header(True))),
)


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    source: str,
    mask: int,
    *,
    fixture: Fixture = SINGLE_PARAMETER,
    acceptance: tuple[bool, ...] | None = None,
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    api, library = build_release(root, cc, flag, source)
    observed = compile_clients(
        root,
        cc,
        flag,
        fixture.preamble,
        fixture.clients,
        acceptance
        if acceptance is not None
        else tuple(accepts(mask, client) for client in MASKS),
    )
    snapshot = inspect(library, api, backend, [flag])
    table = snapshot.cxx_concept_constraints
    if table is None:
        raise ValueError(f"{backend}: missing public constraint table")
    expected = {
        KEY: requirements(mask, fixture.concepts),
        SIBLING_KEY: (fixture.sibling_concept,),
        OTHER_KEY: (),
    }
    if {key for key in table if key.startswith("lambda ")} != expected.keys():
        raise ValueError(f"{backend}: unexpected lambda constraint keys in {table}")
    for key, names in expected.items():
        marker, _, body = table[key].partition(":")
        recorded = sorted(atom.partition("@")[0] for atom in body.split(",") if atom)
        if marker != "conj" or recorded != sorted(f"ref:api::{name}" for name in names):
            raise ValueError(
                f"{backend}: {key} has wrong associated constraints: {table[key]}"
            )
    return snapshot, observed


def check_transition(
    backend: str, old: AbiSnapshot, new: AbiSnapshot, before: int, after: int
) -> None:
    kind = None
    if before != after:
        kind = (
            "CONCEPT_TIGHTENED"
            if accepts(before, after)
            else "CONCEPT_CONSTRAINT_CHANGED"
        )
    check_constraint_finding(backend, old, new, kind, f"{before} -> {after}")


def check_constraint_finding(
    backend: str,
    old: AbiSnapshot,
    new: AbiSnapshot,
    kind: str | None,
    label: str,
) -> None:
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [
        (finding.kind, finding.symbol)
        for finding in findings
        if finding.kind in CONSTRAINT_KINDS
    ]
    expected = [] if kind is None else [(kind, ALIAS)]
    if exact != expected or (
        kind == "CONCEPT_TIGHTENED" and verdict not in {"API_BREAK", "BREAKING"}
    ):
        raise ValueError(f"{backend} {label}: {verdict} {exact}; expected {expected}")


def _check_literal_arguments(
    root: Path, cc: str, flag: str, backend: str, default: AbiSnapshot
) -> None:
    snapshots = []
    for literal in (0, 1):
        expected = tuple((client >> 1) == literal for client in MASKS)
        snapshot, _ = build(
            root / f"literal-{literal}",
            cc,
            flag,
            backend,
            mixed_literal_header(literal),
            2,
            fixture=MIXED_PARAMETERS,
            acceptance=expected,
        )
        snapshots.append(snapshot)
    zero, one = snapshots
    check_constraint_finding(
        backend, zero, one, "CONCEPT_CONSTRAINT_CHANGED", "literal 0 -> 1"
    )
    check_constraint_finding(
        backend, one, zero, "CONCEPT_CONSTRAINT_CHANGED", "literal 1 -> 0"
    )
    check_constraint_finding(
        backend, default, one, None, "defaulted vs explicit literal 1"
    )


def replay(
    root: Path,
    cc: str,
    backend: str,
    edition: str,
    *,
    reduced: bool,
    fixture: Fixture = SINGLE_PARAMETER,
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
    with TABLE.open() as source:
        canonical = [
            ((old, False), (new, False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, MASKS))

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
        plain, alternate = (releases[mask, spelling][0] for spelling in (False, True))
        check_transition(backend, plain, alternate, mask, mask)
        check_transition(backend, alternate, plain, mask, mask)
    for index, (mask, source_header) in enumerate(fixture.controls):
        constrained, _ = build(
            root / f"type-constraint-{index}",
            cc,
            flag,
            backend,
            source_header,
            mask,
            fixture=fixture,
        )
        check_transition(backend, releases[mask, False][0], constrained, mask, mask)
        check_transition(backend, constrained, releases[mask, False][0], mask, mask)
        check_transition(backend, releases[0, False][0], constrained, 0, mask)
    if fixture is MIXED_PARAMETERS:
        _check_literal_arguments(root, cc, flag, backend, releases[2, False][0])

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
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument(
        "--two-parameters", dest="fixture", action="store_const", const=TWO_PARAMETERS
    )
    profiles.add_argument(
        "--mixed-parameters",
        dest="fixture",
        action="store_const",
        const=MIXED_PARAMETERS,
    )
    parser.set_defaults(fixture=SINGLE_PARAMETER)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            args.std,
            reduced=args.reduced,
            fixture=args.fixture,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
