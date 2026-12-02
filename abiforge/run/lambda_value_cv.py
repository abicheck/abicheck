"""Replay the pointer and body observations for by-value receiver qualifiers."""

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
    DECLARATION_FORMS,
    KINDS,
    Form,
)
from abiforge.model.lambda_deduced_object import ALIAS, HEADS
from abiforge.model.lambda_value_cv import (
    CLIENT,
    CV,
    DEPENDENT_RETURN_CONTROL,
    State,
    forwarding_header,
    header,
)
from abiforge.run.lambda_deduced_object import check_transition
from abiforge.run.lambda_explicit_object import check_cxx20_rejects_explicit_object
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_value_cv.csv"
Row = tuple[State, State]


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
) -> tuple[AbiSnapshot, int]:
    api, library = build_release(root, cc, flag, header(state))
    run([cc, flag, "-pedantic-errors", "-x", "c++", "-", "-o", "client"], root, CLIENT)
    output = run(["./client"], root).stdout.split()
    expected = (state[0], *range(len(CV)))
    if tuple(map(int, output)) != expected:
        raise ValueError(
            f"{state}: expected receiver cv codes {expected}, got {output}"
        )
    snapshot = inspect(library, api, backend, [flag])
    if snapshot.lambda_call_kinds != {
        ALIAS: KINDS[Form.VALUE],
        "unchanged::Callback": "member",
    }:
        raise ValueError(
            f"{backend} {state}: wrong lambda call forms {snapshot.lambda_call_kinds}"
        )
    return snapshot, int(output[0])


def replay(
    root: Path,
    cc: str,
    backend: str,
    edition: str,
    *,
    reduced: bool,
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    check_cxx20_rejects_explicit_object(root, cc, header((3, False)))
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        DEPENDENT_RETURN_CONTROL,
    )
    states = tuple(product(range(len(CV)), (False, True)))
    releases = {
        state: build(root / f"release-{i}", cc, flag, backend, state)
        for i, state in enumerate(states)
    }
    schedules: dict[str, list[Row]] = {"pointer": [], "body": []}
    with TABLE.open() as source:
        for kind, old_cv, new_cv in csv.reader(source):
            schedules[kind].append(((int(old_cv), False), (int(new_cv), False)))
    reference = list(product(states, states))

    def body_observed(row: Row) -> tuple[int, int]:
        old, new = row
        return releases[old][1], releases[new][1]

    pointer_rows = schedules["pointer"]
    if len(pointer_rows) != 1 or pointer_rows[0] not in reference:
        raise ValueError(
            "wrong Lean schedule for the single verified pointer observation"
        )
    body_keys = [body_observed(row) for row in schedules["body"]]
    if set(body_keys) != {body_observed(row) for row in reference} or len(
        set(body_keys)
    ) != len(body_keys):
        raise ValueError("compiler body outputs differ from the Lean projection")

    pointer = DECLARATION_FORMS[Form.VALUE]
    body_rows = schedules["body"] if reduced else reference
    for old, new in body_rows:
        check_transition(
            backend,
            releases[old][0],
            releases[new][0],
            pointer,
            pointer,
            forms=DECLARATION_FORMS,
        )

    # Compare each spelling and qualification with a genuinely different receiver form.
    api, library = build_release(root / "forwarding", cc, flag, forwarding_header())
    forwarding = inspect(library, api, backend, [flag])
    forwarding_form = DECLARATION_FORMS[Form.FORWARDING]
    for snapshot, _ in releases.values():
        check_transition(
            backend,
            forwarding,
            snapshot,
            forwarding_form,
            pointer,
            forms=DECLARATION_FORMS,
        )
        check_transition(
            backend,
            snapshot,
            forwarding,
            pointer,
            forwarding_form,
            forms=DECLARATION_FORMS,
        )

    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "pointer_scenarios": len(pointer_rows if reduced else reference),
        "body_scenarios": len(body_rows),
        "compact_body_observations": body_keys,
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
