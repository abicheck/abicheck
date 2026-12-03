"""Check a concrete lambda address and two forwarding receiver specializations."""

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
from abiforge.model.lambda_deduced_object import (
    ALIAS,
    CLIENT_PREAMBLE,
    CLIENTS,
    CONST_LVALUE_FORM,
    CONST_LVALUE_KIND,
    DECLARATION_FORMS,
    HEADS,
    KINDS,
    State,
    accepts,
    header,
)
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_deduced_object.csv"
)


def compile_clients(
    root: Path,
    cc: str,
    flag: str,
    preamble: str,
    clients: tuple[str, ...],
    expected: tuple[bool, ...],
) -> tuple[bool, ...]:
    observed = []
    for index, (source, should_accept) in enumerate(
        zip(clients, expected, strict=True)
    ):
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            preamble + source + "\n",
            check=False,
        )
        accepted = result.returncode == 0
        if accepted != should_accept or (
            not accepted
            and (
                result.returncode != 1 or "static assertion failed" not in result.stderr
            )
        ):
            raise ValueError(
                f"{root.name} client {index}: unexpected result: {result.stderr}"
            )
        observed.append(accepted)
    return tuple(observed)


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
    *,
    const_receiver: bool = False,
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    deduced, _ = state
    api, library = build_release(
        root, cc, flag, header(state, const_receiver=const_receiver)
    )
    expected = (
        (True, False, True, False)
        if const_receiver
        else tuple(accepts(deduced, client) for client in range(len(CLIENTS)))
    )
    observed = compile_clients(root, cc, flag, CLIENT_PREAMBLE, CLIENTS, expected)
    snapshot = inspect(library, api, backend, [flag])
    expected_kinds = {
        "unchanged::Callback": "member",
        ALIAS: CONST_LVALUE_KIND if const_receiver else KINDS[deduced],
    }
    if snapshot.lambda_call_kinds != expected_kinds:
        raise ValueError(
            f"{backend} {state}: wrong lambda call forms {snapshot.lambda_call_kinds}"
        )
    return snapshot, observed


def check_transition(
    backend: str,
    old: AbiSnapshot,
    new: AbiSnapshot,
    before: str,
    after: str,
    *,
    forms: tuple[str, ...] = (*DECLARATION_FORMS, CONST_LVALUE_FORM),
) -> None:
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [
        (f.symbol, f.old_value, f.new_value)
        for f in findings
        if f.kind == "TYPEDEF_BASE_CHANGED"
        and (f.old_value in forms or f.new_value in forms)
    ]
    expected = [] if before == after else [("Callback", before, after)]
    if exact != expected or (expected and verdict not in {"API_BREAK", "BREAKING"}):
        raise ValueError(
            f"{backend} {before} -> {after}: {verdict} {exact}; expected {expected}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, header((True, False)))
    states = tuple(product((False, True), (False, True)))
    releases = {
        state: build(root / f"release-{i}", cc, flag, backend, state)
        for i, state in enumerate(states)
    }
    with TABLE.open() as source:
        canonical = [
            ((bool(old), False), (bool(new), False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, range(len(CLIENTS))))
    selected = canonical if reduced else reference

    def observe(row: tuple[State, State, int]) -> tuple[bool, bool, bool, bool]:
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
    for deduced in (False, True):
        plain, alternate = releases[deduced, False][0], releases[deduced, True][0]
        form = DECLARATION_FORMS[deduced]
        check_transition(backend, plain, alternate, form, form)
        check_transition(backend, alternate, plain, form, form)
    _, const_control = build(
        root / "const-receiver", cc, flag, backend, (True, False), const_receiver=True
    )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projected,
        "const_receiver_control": const_control,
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
