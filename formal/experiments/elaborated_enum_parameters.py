"""Replay exact enum parameter types at one stable C-linked export."""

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
from abiforge.model.elaborated_enum_parameters import (
    STATES,
    SYMBOL,
    State,
    client,
    expected_findings,
    header,
    provider,
    resolved_type,
    semantics,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/elaborated_enum_parameters.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build(
    root: Path,
    state: State,
    standard: str,
    compiler: str,
    backend: str,
    *,
    hidden: bool = False,
    depth: str = "headers",
) -> Path:
    root.mkdir()
    api, source, lib = (
        root / name for name in ("api.hpp", "provider.cpp", "libprobe.so")
    )
    api.write_text(header(state, hidden=hidden))
    source.write_text(provider(state))
    flag = f"-std={standard}"
    compile_args = [
        compiler,
        flag,
        "-pedantic-errors",
        "-fPIC",
        "-c",
        str(source),
        "-o",
        "provider.o",
    ]
    run(compile_args, root)
    run([compiler, "-shared", "-s", "provider.o", "-o", lib], root)
    exports = run(["nm", "-D", "--defined-only", lib], root).stdout
    if [line.split()[-1] for line in exports.splitlines()] != [SYMBOL]:
        raise ValueError(f"{root}: expected one stable C export")
    frozen = [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"]
    run(frozen, root, client(state))
    if hidden:
        rejected = run(
            frozen, root, '#include "api.hpp"\nusing Plain = west::Code;\n', check=False
        )
        if rejected.returncode != 1:
            raise ValueError(
                (root, "the unelaborated name should be hidden", rejected.stderr)
            )
    database = root / "compile_commands.json"
    database.write_text(
        json.dumps(
            [{"directory": str(root), "file": str(source), "arguments": compile_args}]
        )
    )
    snap = snapshot(
        lib,
        [api],
        version="1",
        is_cxx=True,
        backend=backend,
        gcc_options=flag,
        sources=root if depth == "source" else None,
        build_info=database if depth == "source" else None,
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError(f"{root}: {backend} header evidence unavailable")
    output = root / "snapshot.json"
    save_snapshot(snap, output)
    return output


def check_pair(
    snapshots: dict[State, Path],
    old: State,
    new: State,
    *,
    depth: str = "headers",
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=snapshots[old]),
            InputSpec(path=snapshots[new]),
            depth=depth,
            contract="all",
        )
    ).diff
    expected = expected_findings(old, new)
    verdict = "BREAKING" if expected else "NO_CHANGE"
    findings = [
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
    ]
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, (verdict, expected), (diff.verdict.name, findings)))
    return dict(old=old, new=new, verdict=verdict, findings=findings)


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots = {
        state: build(
            root / "-".join(map(str, state)), state, standard, compiler, backend
        )
        for state in STATES
    }
    canonical = {semantics(state): state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            (canonical[a], canonical[b])
            for a, b in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(itertools.product(STATES, repeat=2))
    if {(resolved_type(a), resolved_type(b)) for a, b in schedule} != {
        (resolved_type(a), resolved_type(b)) for a, b in reference
    }:
        raise ValueError("Lean schedule differs from the compiler-checked types")
    selected = schedule if reduced else reference
    lookup = ((0, 0, 0), (0, 0, 1))
    controls = {
        state: build(
            root / f"hidden-{state[-1]}",
            state,
            standard,
            compiler,
            backend,
            hidden=True,
        )
        for state in lookup
    }
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[check_pair(snapshots, a, b) for a, b in selected],
        spelling_controls=[
            check_pair(snapshots, canonical[semantics(state)], state)
            for state in STATES
            if state[-1]
        ],
        lookup_control=check_pair(controls, *lookup),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-elaborated-enum-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
