"""Replay direct label changes through frozen clients and saved source reports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.labels import (
    CLIENT,
    STATES,
    SUBJECT,
    State,
    header,
    observation,
    trailing_control,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .asm_declaration import build_release, capture

TABLE = Path(__file__).resolve().parents[1] / "fixtures/labels.csv"
EDITIONS = ("c++23", "c++26")


def build(
    root: Path,
    declaration: str,
    expected: tuple[int, int],
    standard: str,
    compiler: str,
    *,
    extra_flags: tuple[str, ...] = (),
) -> tuple[Path, tuple[int, int]]:
    build_release(root, declaration, standard, compiler, extra_flags=extra_flags)
    run(
        [
            compiler,
            f"-std={standard}",
            "-pedantic-errors",
            *extra_flags,
            "-x",
            "c++",
            "-",
            "-o",
            "client",
        ],
        root,
        CLIENT,
    )
    result = run([root / "client"], root, check=False)
    outputs = divmod(result.returncode, 10)
    if outputs != expected:
        raise ValueError((root, expected, outputs, result.stderr))
    return capture(root, standard), outputs


def check_pair(old: Path, new: Path, *, changed: bool) -> dict[str, object]:
    result = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="source", contract="all"
        )
    ).diff
    actual = result.verdict.name, [(c.kind.value, c.symbol) for c in result.changes]
    expected = (
        ("COMPATIBLE_WITH_RISK", [("inline_body_changed", SUBJECT)])
        if changed
        else ("NO_CHANGE", [])
    )
    if actual != expected:
        raise ValueError((old.parent.name, new.parent.name, expected, actual))
    return dict(verdict=actual[0], findings=actual[1])


def replay(root: Path, edition: str, compiler: str, *, reduced: bool) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots = {}
    outcomes = {}
    for state in STATES:
        path, observed = build(
            root / "-".join(map(str, state)),
            header(state),
            observation(state),
            standard,
            compiler,
        )
        snapshots[state] = path
        outcomes[state] = observed
    canonical = {outcomes[state]: state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((a, b), (c, d))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(outcomes[a], outcomes[b]) for a, b in reference}:
        raise ValueError("Lean schedule differs from the ordered client outputs")
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        return dict(
            old=a,
            new=b,
            **check_pair(
                snapshots[a], snapshots[b], changed=outcomes[a] != outcomes[b]
            ),
        )

    implicit, explicit = [
        build(root / name, trailing_control(null), (6, 5), standard, compiler)[0]
        for name, null in (("implicit_null", False), ("explicit_null", True))
    ]
    return dict(
        edition=edition,
        compiler=compiler,
        backend="clang-source",
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        outcomes=[(state, outcomes[state]) for state in STATES],
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[outcomes[state]], state) for state in STATES if state[-1]
        ],
        trailing_control=check_pair(implicit, explicit, changed=False),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-labels-") as work:
        receipt = replay(Path(work), args.std, args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
