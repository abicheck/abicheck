"""Check #embed bytes with GCC or Clang and compare saved header evidence."""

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
from abiforge.model.embed_resources import (
    SUBJECT,
    client,
    header,
    initialized_bytes,
    resources,
)
from abiforge.model.string_literal_arrays import STATES, State, semantics
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/embed_resources.csv"


def build(
    root: Path, state: State, compiler: str, flag: str, *, pedantic: bool
) -> Path:
    api, library = build_release(
        root,
        compiler,
        flag,
        header(state),
        pedantic=pedantic,
        resources=resources(state),
    )
    diagnostics = ["-pedantic-errors"] if pedantic else []
    run(
        [compiler, flag, *diagnostics, "-fsyntax-only", "-x", "c++", "-"],
        root,
        client(state),
    )
    snap = snapshot(
        library, [api], version="1", is_cxx=True, backend="clang", gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != "clang":
        raise ValueError(f"{root}: Clang header evidence unavailable")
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
    before, after = initialized_bytes(old), initialized_bytes(new)
    expected = (
        [("constant_changed", SUBJECT, f"0x{before.hex()}", f"0x{after.hex()}")]
        if before != after
        else []
    )
    findings = [
        (change.kind.value, change.symbol, change.old_value, change.new_value)
        for change in diff.changes
    ]
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, (verdict, expected), (diff.verdict.name, findings)))
    return dict(old=old, new=new, verdict=verdict, findings=findings)


def compact_schedule(canonical: dict[int, State]) -> list[tuple[State, State]]:
    schedule = []
    with TABLE.open() as file:
        for left, right, before, after in csv.reader(file):
            old, new = canonical[int(left)], canonical[int(right)]
            if (initialized_bytes(old), initialized_bytes(new)) != (
                bytes.fromhex(before),
                bytes.fromhex(after),
            ):
                raise ValueError("Lean and compiler-checked array values disagree")
            schedule.append((old, new))
    return schedule


def replay(root: Path, compiler: str, *, reduced: bool) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{compiler} does not support a C++26 standard flag")
    version = run([compiler, "--version"], root).stdout.splitlines()[0]
    # Clang 19 diagnoses #embed as a C23 extension in C++26 mode.
    pedantic = "clang" not in version.lower()
    snapshots = {
        state: build(
            root / "-".join(map(str, state)),
            state,
            compiler,
            f"-std={standard}",
            pedantic=pedantic,
        )
        for state in STATES
    }
    canonical = {semantics(state): state for state in STATES if state[-1] == 0}
    reference = list(itertools.product(STATES, repeat=2))
    compact = compact_schedule(canonical)
    observed = {(initialized_bytes(a), initialized_bytes(b)) for a, b in reference}
    if len(compact) != len(observed) or observed != {
        (initialized_bytes(a), initialized_bytes(b)) for a, b in compact
    }:
        raise ValueError(
            "Lean schedule does not cover the compiler-checked byte arrays"
        )
    selected = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=version,
        compiler_flag=f"-std={standard}",
        pedantic_errors=pedantic,
        backend="clang",
        compiler_checked_releases=len(snapshots),
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[check_pair(snapshots, old, new) for old, new in selected],
        spelling_controls=[
            check_pair(snapshots, canonical[semantics(state)], state)
            for state in STATES
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-embed-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
