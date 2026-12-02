"""Replay the Lean schedule for const lvalue explicit-object lambda templates."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_const_object import (
    CLIENT_PREAMBLE,
    CLIENTS,
    DECLARATION_FORMS,
    KINDS,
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

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_const_object.csv"


def build(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    form, _ = state
    api, library = build_release(root, cc, flag, header(state))
    expected = tuple(accepts(form, index) for index in range(len(CLIENTS)))
    observed = compile_clients(root, cc, flag, CLIENT_PREAMBLE, CLIENTS, expected)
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
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, header((Form.CONST_LVALUE, False)))
    states = tuple(product(Form, (False, True)))
    releases = {
        state: build(root / f"release-{i}", cc, flag, backend, state)
        for i, state in enumerate(states)
    }
    with TABLE.open() as source:
        canonical = [
            ((Form(old), False), (Form(new), False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, range(len(CLIENTS))))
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
        )
    for kind in Form:
        plain, alternate = releases[kind, False][0], releases[kind, True][0]
        form = DECLARATION_FORMS[kind]
        check_transition(backend, plain, alternate, form, form)
        check_transition(backend, alternate, plain, form, form)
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
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
