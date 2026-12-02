"""Replay Lean schedules for explicit-object lambda templates."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_const_object import (
    ALL_CLIENTS,
    ALL_PREAMBLE,
    BASE_FORMS,
    CLIENT_PREAMBLE,
    CLIENTS,
    DECLARATION_FORMS,
    KINDS,
    LVALUE_FORMS,
    QUALIFIERS_CLIENTS,
    QUALIFIERS_PREAMBLE,
    Form,
    State,
    accepts,
    header,
)
from abiforge.model.lambda_deduced_object import ALIAS, HEADS
from abiforge.run.lambda_deduced_object import check_transition, compile_clients
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_FIXTURES = Path(__file__).resolve().parents[2] / "formal/fixtures"


@dataclass(frozen=True)
class Schedule:
    forms: tuple[Form, ...]
    preamble: str
    clients: tuple[str, ...]
    table: str


CONST_LVALUE_SCHEDULE = Schedule(
    BASE_FORMS, CLIENT_PREAMBLE, CLIENTS, "lambda_const_object.csv"
)
LVALUE_QUALIFIERS_SCHEDULE = Schedule(
    LVALUE_FORMS,
    QUALIFIERS_PREAMBLE,
    QUALIFIERS_CLIENTS,
    "lambda_lvalue_qualifiers.csv",
)
VALUE_AND_RVALUE_SCHEDULE = Schedule(
    tuple(Form), ALL_PREAMBLE, ALL_CLIENTS, "lambda_value_and_rvalue.csv"
)


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
    *,
    schedule: Schedule = CONST_LVALUE_SCHEDULE,
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    form, _ = state
    api, library = build_release(root, cc, flag, header(state))
    expected = tuple(
        accepts(form, index, len(schedule.forms))
        for index in range(len(schedule.clients))
    )
    observed = compile_clients(
        root, cc, flag, schedule.preamble, schedule.clients, expected
    )
    snapshot = inspect(library, api, backend, [flag])
    if snapshot.lambda_call_kinds != {
        ALIAS: KINDS[form],
        "unchanged::Callback": "member",
    }:
        raise ValueError(
            f"{backend} {state}: wrong lambda call forms {snapshot.lambda_call_kinds}"
        )
    return snapshot, observed


def replay(
    root: Path,
    cc: str,
    backend: str,
    edition: str,
    *,
    reduced: bool = False,
    schedule: Schedule = CONST_LVALUE_SCHEDULE,
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, header((schedule.forms[-1], False)))
    states = tuple(product(schedule.forms, (False, True)))
    releases = {
        state: build(
            root / f"release-{i}",
            cc,
            flag,
            backend,
            state,
            schedule=schedule,
        )
        for i, state in enumerate(states)
    }
    with (_FIXTURES / schedule.table).open() as source:
        canonical = [
            ((Form(old), False), (Form(new), False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, range(len(schedule.clients))))
    selected = canonical if reduced else reference

    def observe(row: tuple[State, State, int]) -> tuple[Form, Form, bool, bool]:
        old, new, client = row
        return old[0], new[0], releases[old][1][client], releases[new][1][client]

    projected = [observe(row) for row in canonical]
    if set(projected) != {observe(row) for row in reference} or len(
        set(projected)
    ) != len(projected):
        raise ValueError("compiler outcomes differ from the Lean projection")

    pairs = sorted({(old, new) for old, new, _ in selected})
    for old, new in pairs:
        check_transition(
            backend,
            releases[old][0],
            releases[new][0],
            DECLARATION_FORMS[old[0]],
            DECLARATION_FORMS[new[0]],
            forms=DECLARATION_FORMS,
        )
    for kind in schedule.forms:
        plain, alternate = releases[kind, False][0], releases[kind, True][0]
        form = DECLARATION_FORMS[kind]
        check_transition(backend, plain, alternate, form, form, forms=DECLARATION_FORMS)
        check_transition(backend, alternate, plain, form, form, forms=DECLARATION_FORMS)
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projected,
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
        "--all-lvalue-qualifiers",
        dest="schedule",
        action="store_const",
        const=LVALUE_QUALIFIERS_SCHEDULE,
    )
    profiles.add_argument(
        "--value-and-rvalue-forms",
        dest="schedule",
        action="store_const",
        const=VALUE_AND_RVALUE_SCHEDULE,
    )
    parser.set_defaults(schedule=CONST_LVALUE_SCHEDULE)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            args.std,
            reduced=args.reduced,
            schedule=args.schedule,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
