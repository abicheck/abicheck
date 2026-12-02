"""Compare C++23 size-suffixed literals through compiler-checked snapshots."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.size_suffix import (
    STATES,
    TYPES,
    client,
    expected_pair,
    header,
    observation,
    spelling,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/size_suffix.csv"
EDITIONS = ("c++23", "c++26")
BOUNDARIES = (
    ("negative", "-(1z)", ("long", -1)),
    ("maximum", "0xffff'ffff'ffff'ffffuz", ("unsigned long", (1 << 64) - 1)),
)


def assert_literal(
    root: Path, compiler: str, flag: str, expected: tuple[str, int]
) -> None:
    run(
        [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        client(*expected),
    )


def capture(
    root: Path,
    expression: str,
    expected: tuple[str, int],
    flag: str,
    compiler: str,
    backend: str,
) -> Path:
    api, library = build_release(root, compiler, flag, header(expression))
    assert_literal(root, compiler, flag, expected)
    snap = snapshot(
        library, [api], version="1", is_cxx=True, backend=backend, gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError(f"{root}: {backend} header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path


def check_pair(
    old: Path,
    new: Path,
    before: tuple[str, int],
    after: tuple[str, int],
    backend: str,
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    actual = (
        diff.verdict.name,
        sorted(
            (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
        ),
    )
    verdict, findings = expected_pair(before, after, backend)
    if actual != (verdict, sorted(findings)):
        raise ValueError(
            (old.parent.name, new.parent.name, (verdict, findings), actual)
        )
    return dict(verdict=actual[0], findings=actual[1])


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    flag = f"-std={standard}"
    snapshots = {
        state: capture(
            root / "-".join(map(str, state)),
            spelling(state),
            observation(state),
            flag,
            compiler,
            backend,
        )
        for state in STATES
    }
    canonical = {observation(state): state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((TYPES[a], v), (TYPES[b], w))
            for a, v, b, w in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(observation(a), observation(b)) for a, b in reference}:
        raise ValueError(
            "Lean schedule differs from the compiler-checked type and value pairs"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a, b):
        return dict(
            old=a,
            new=b,
            **check_pair(
                snapshots[a], snapshots[b], observation(a), observation(b), backend
            ),
        )

    boundary_controls = []
    for label, expression, observed in BOUNDARIES:
        path = capture(root / label, expression, observed, flag, compiler, backend)
        base = observed[0], 17
        base_path = snapshots[canonical[base]]
        boundary_controls.append(
            dict(
                expression=expression,
                observation=observed,
                forward=check_pair(base_path, path, base, observed, backend),
                reverse=check_pair(path, base_path, observed, base, backend),
            )
        )
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[observation(state)], state)
            for state in STATES
            if state[-1]
        ],
        boundary_controls=boundary_controls,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-size-suffix-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
