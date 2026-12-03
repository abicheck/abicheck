"""Verify exact narrow string array contents across spellings and stored reports."""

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
from abiforge.model import conditional_string_escape, string_literal_arrays
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.string_literal_arrays import (
    STATES,
    SUBJECT,
    State,
    initialized_bytes,
    semantics,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/string_literal_arrays.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build(
    root: Path,
    state: State,
    standard: str,
    compiler: str,
    backend: str,
    *,
    conditional: bool = False,
) -> Path:
    model = conditional_string_escape if conditional else string_literal_arrays
    if conditional:
        standard = "gnu++" + standard.removeprefix("c++")
    flag = f"-std={standard}"
    api, library = build_release(
        root, compiler, flag, model.header(state), pedantic=not conditional
    )
    diagnostics = [] if conditional else ["-pedantic-errors"]
    run(
        [compiler, flag, *diagnostics, "-fsyntax-only", "-x", "c++", "-"],
        root,
        model.client(state),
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
    snapshots: dict[State, Path], old: State, new: State, *, conditional: bool = False
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=snapshots[old]),
            InputSpec(path=snapshots[new]),
            depth="headers",
            contract="all",
        )
    ).diff
    values = (
        conditional_string_escape.initialized_bytes
        if conditional
        else initialized_bytes
    )
    before, after = values(old), values(new)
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


def replay(
    root: Path,
    edition: str,
    compiler: str,
    backend: str,
    *,
    reduced: bool,
    conditional: bool = False,
) -> dict:
    if conditional and edition == "c++20":
        raise ValueError("the conditional escape witness starts at C++23")
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    values = (
        conditional_string_escape.initialized_bytes
        if conditional
        else initialized_bytes
    )
    profile = {}
    if conditional:
        strict = run(
            [
                compiler,
                f"-std={standard}",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            root,
            conditional_string_escape.header((0, 0, 0)),
            check=False,
        )
        if strict.returncode not in (0, 1) or (strict.returncode and not strict.stderr):
            raise ValueError((compiler, standard, strict.stderr))
        profile["strict_accepts_conditional_escape"] = strict.returncode == 0
    snapshots = {
        state: build(
            root / "-".join(map(str, state)),
            state,
            standard,
            compiler,
            backend,
            conditional=conditional,
        )
        for state in STATES
    }
    canonical = {semantics(state): state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        compact = [
            (canonical[left], canonical[right])
            for left, right in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(itertools.product(STATES, repeat=2))
    reference_values = {(values(a), values(b)) for a, b in reference}
    if reference_values != {(values(a), values(b)) for a, b in compact}:
        raise ValueError("Lean schedule differs from the compiler-checked byte arrays")
    selected = compact if reduced else reference
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        **profile,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[
            check_pair(snapshots, a, b, conditional=conditional) for a, b in selected
        ],
        spelling_controls=[
            check_pair(
                snapshots, canonical[semantics(state)], state, conditional=conditional
            )
            for state in STATES
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++23")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--conditional-escapes", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-string-literal-") as work:
        receipt = replay(
            Path(work),
            args.std,
            args.cc,
            args.backend,
            reduced=args.reduced,
            conditional=args.conditional_escapes,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
