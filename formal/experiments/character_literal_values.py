"""Replay promoted character values through compilers and stored reports."""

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
from abiforge.model.character_literal_values import (
    STATES,
    SUBJECT,
    State,
    client,
    header,
    value,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/character_literal_values.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build(
    root: Path, state: State, standard: str, year: int, compiler: str, backend: str
) -> Path:
    flag = f"-std={standard}"
    api, library = build_release(root, compiler, flag, header(state, year))
    run(
        [
            compiler,
            flag,
            "-fsigned-char",
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        root,
        client(value(state)),
    )
    snap = snapshot(
        library,
        [api],
        version="1",
        is_cxx=True,
        backend=backend,
        gcc_options=f"{flag} -fsigned-char",
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError(f"{root}: {backend} header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path


def check_pair(
    snapshots: dict[State, Path], old: State, new: State
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=snapshots[old]),
            InputSpec(path=snapshots[new]),
            depth="headers",
            contract="all",
        )
    ).diff
    before, after = value(old), value(new)
    expected = (
        [("constant_changed", SUBJECT, str(before), str(after))]
        if before != after
        else []
    )
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    findings = [
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
    ]
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, (verdict, expected), (diff.verdict.name, findings)))
    return dict(old=old, new=new, verdict=verdict, findings=findings)


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    mode = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(compiler, mode)
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots = {
        state: build(
            root / "-".join(map(str, state)),
            state,
            standard,
            mode.year,
            compiler,
            backend,
        )
        for state in STATES
    }
    canonical = {value(state): state for state in STATES if state[1] == 0}
    with TABLE.open() as file:
        schedule = [tuple(map(int, row)) for row in csv.reader(file)]
    reference = list(itertools.product(STATES, repeat=2))
    if set(schedule) != {(value(a), value(b)) for a, b in reference}:
        raise ValueError(
            "Lean schedule differs from the compiler-checked integer values"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        char_mode="signed",
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[check_pair(snapshots, a, b) for a, b in selected],
        spelling_controls=[
            check_pair(snapshots, canonical[value(state)], state)
            for state in STATES
            if state[1]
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
    with tempfile.TemporaryDirectory(prefix="abiforge-character-value-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
