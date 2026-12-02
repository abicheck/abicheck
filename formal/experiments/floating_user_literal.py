"""Replay evaluated integer constants initialized by floating user-defined literals."""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import tempfile
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.floating_user_literal import (
    STATES,
    SUBJECT,
    VALUES,
    client,
    header,
    value,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/floating_user_literal.csv"
EDITIONS = ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26")


def build(root: Path, state, edition: str, compiler: str, backend: str):
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    flag = f"-std={standard}"
    declaration = header(state, STANDARD_BY_NAME[edition].year)
    api, library = build_release(root, compiler, flag, declaration)
    outcomes = {}
    for expected in VALUES:
        result = run(
            [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            client(expected),
            check=False,
        )
        accepted = result.returncode == 0
        if accepted != (value(state) == expected) or (
            not accepted
            and (result.returncode != 1 or "frozen literal value" not in result.stderr)
        ):
            raise ValueError((state, expected, result.returncode, result.stderr))
        outcomes[expected] = accepted
    snap = snapshot(
        library, [api], version="1", is_cxx=True, backend=backend, gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError(f"{root}: {backend} header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path, outcomes


def compare(old: Path, new: Path, before: int, after: int) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    constants = [
        [change.symbol, change.old_value, change.new_value]
        for change in diff.changes
        if change.kind.value == "constant_changed"
    ]
    expected = [[SUBJECT, str(before), str(after)]] if before != after else []
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    if (diff.verdict.name, constants) != (verdict, expected):
        raise ValueError((old, new, verdict, expected, diff.verdict, diff.changes))
    return dict(verdict=diff.verdict.name, constants=constants)


def replay(root: Path, edition: str, compiler: str, backend: str, *, reduced: bool):
    released = {
        state: build(
            root / "-".join(map(str, state)), state, edition, compiler, backend
        )
        for state in STATES
    }
    reference = list(itertools.product(STATES, STATES, VALUES))
    with TABLE.open() as source:
        table = [tuple(map(int, row)) for row in csv.reader(source)]
    canonical = {value(state): state for state in STATES if state[-1] == "decimal"}
    compact = [
        (canonical[old], canonical[new], expected) for old, new, expected in table
    ]

    def observe(row):
        old, new, expected = row
        return (
            value(old),
            value(new),
            released[old][1][expected],
            released[new][1][expected],
        )

    if {observe(row) for row in reference} != {observe(row) for row in compact}:
        raise ValueError("Lean schedule differs from the compiler observation set")
    selected = compact if reduced else reference
    pairs = {
        (old, new): compare(released[old][0], released[new][0], value(old), value(new))
        for old, new in dict.fromkeys((old, new) for old, new, _ in selected)
    }
    controls = [
        compare(
            released[canonical[value(state)]][0],
            released[state][0],
            value(state),
            value(state),
        )
        for state in STATES
        if state[-1] != "decimal"
    ]
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        compared_release_pairs=len(pairs),
        spelling_controls=controls,
        rows=[
            dict(
                old=old,
                new=new,
                client=expected,
                observation=observe((old, new, expected)),
                **pairs[old, new],
            )
            for old, new, expected in selected
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-literal-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
