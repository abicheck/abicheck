"""Replay literal type, rounding and spelling edits with compiler and checker evidence."""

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
from abiforge.model.builtin_floating_literal import (
    MANGLED,
    SUBJECT,
    TYPES,
    State,
    client,
    header,
    report_value,
    semantics,
    states,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/builtin_floating_literal.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build(root: Path, state: State, edition: str, compiler: str, backend: str) -> Path:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    flag = f"-std={standard}"
    api, library = build_release(root, compiler, flag, header(state))
    run(
        [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        client(state),
    )
    snap = snapshot(
        library, [api], version="1", is_cxx=True, backend=backend, gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError(f"{root}: {backend} header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path


def check_pair(
    old_snapshot: Path, new_snapshot: Path, old: State, new: State
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old_snapshot),
            InputSpec(path=new_snapshot),
            depth="headers",
            contract="all",
        )
    ).diff
    before, after = report_value(old), report_value(new)
    expected = []
    if old[0] != new[0]:
        expected.append(
            (
                "var_type_changed",
                MANGLED,
                f"const {TYPES[old[0]]}",
                f"const {TYPES[new[0]]}",
            )
        )
    if before != after:
        expected.append(("constant_changed", SUBJECT, before, after))
    # A type-only edit can also change the observed alignment. This lane
    # compares the declared type and exact value independently of alignment.
    relevant = [
        (change.kind.value, change.symbol, change.old_value, change.new_value)
        for change in diff.changes
        if not (change.kind.value == "var_alignment_changed" and old[0] != new[0])
    ]
    # No library exports the constant, so each client has a copy of its own.
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    if (diff.verdict.name, sorted(relevant)) != (verdict, sorted(expected)):
        raise ValueError((old, new, (verdict, expected), (diff.verdict.name, relevant)))
    return dict(verdict=diff.verdict.name, findings=sorted(relevant))


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    domain = states(STANDARD_BY_NAME[edition].year)
    releases = {
        state: build(
            root / "-".join(map(str, state)), state, edition, compiler, backend
        )
        for state in domain
    }
    canonical = {semantics(state): state for state in domain if state[-1] == 0}
    with TABLE.open() as file:
        indices = [
            (old, new)
            for count, old, new in (map(int, row) for row in csv.reader(file))
            if count == len(canonical)
        ]
    reference = list(itertools.product(domain, repeat=2))
    if set(indices) != {(semantics(old), semantics(new)) for old, new in reference}:
        raise ValueError("Lean schedule differs from the compiler observation set")
    selected = (
        [(canonical[a], canonical[b]) for a, b in indices] if reduced else reference
    )
    rows = [
        dict(old=old, new=new, **check_pair(releases[old], releases[new], old, new))
        for old, new in selected
    ]
    controls = [
        dict(
            old=canonical[semantics(state)],
            new=state,
            **check_pair(
                releases[canonical[semantics(state)]],
                releases[state],
                canonical[semantics(state)],
                state,
            ),
        )
        for state in domain
        if state[-1] != 0
    ]
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=rows,
        spelling_controls=controls,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-float-suffix-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
