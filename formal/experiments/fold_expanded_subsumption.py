"""Replay the Lean schedule for the ordering of folded overload constraints."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abicheck.diff_build_config import diff_matrix
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.fold_expanded_subsumption import (
    COMPOUND_FORMS,
    CONTROLS,
    ERRORS,
    FALLBACK,
    FORMS,
    HEADS,
    LOGICAL_OPERATOR_HEAD,
    PACKS,
    PREFERRED,
    RETURN_TYPES,
    client,
    header,
    resolution,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abicheck.model.probe_matrix import MatrixSnapshot
    from abicheck.model.snapshot import AbiSnapshot
    from abiforge.model.lambda_constraints import State

TABLE = Path(__file__).resolve().parents[1] / "fixtures/fold_expanded_subsumption.csv"
COMPOUND_TABLE = TABLE.with_name("fold_compound_operands.csv")
DISJUNCTION_TABLE = TABLE.with_name("fold_disjunctive_base.csv")
CONSTRAINT_KINDS = {
    "concept_constraint_changed",
    "concept_tightened",
    "concept_removed",
}
EDITIONS = ("c++20", "c++23", "c++26")


def _probe_name(index: int, want: int) -> str:
    return f"pack-{index}-{RETURN_TYPES[want]}"


def _observed(matrix: MatrixSnapshot, index: int) -> int:
    probes = {r.probe_id: r for r in matrix.results}
    pair = {want: probes[_probe_name(index, want)] for want in RETURN_TYPES}
    accepted = [
        want for want, result in pair.items() if result.object_path and not result.error
    ]
    if len(accepted) == 1:
        return accepted[0]
    if not accepted:
        for outcome, diagnostic in ERRORS.items():
            if all(
                (r.error or "").startswith("compilation failed (rc=1):")
                and diagnostic in (r.error or "").lower()
                for r in pair.values()
            ):
                return outcome
    raise ValueError(f"pack {index}: inconclusive overload probes {pair}")


def build(
    root: Path,
    state: State,
    compiler: str,
    flag: str,
    backend: str,
    *,
    expanded: bool,
    compound: bool = False,
    base_disjunction: bool = False,
) -> tuple[AbiSnapshot, MatrixSnapshot, tuple[int, ...]]:
    source = header(state, compound=compound, base_disjunction=base_disjunction)
    api, library = build_release(root, compiler, flag, source)
    snapshot = inspect(library, api, backend, [flag])
    table = snapshot.cxx_concept_constraints or {}
    if not {f"template {key}" for key in (FALLBACK, PREFERRED)} <= table.keys():
        raise ValueError(
            f"{backend}: incomplete overload evidence for {state}: {table}"
        )
    packs = (*PACKS, *CONTROLS)
    manifest = {
        "name": "fold-expanded-subsumption",
        "release_root": str(root),
        "configurations": [
            {
                "id": "driver",
                "compiler": compiler,
                "flags": [flag, "-pedantic-errors"],
                "include_dirs": [str(root)],
            }
        ],
        "probes": [
            {
                "name": _probe_name(index, want),
                "headers": [api.name],
                "body": client(pack, want),
            }
            for index, pack in enumerate(packs)
            for want in RETURN_TYPES
        ],
    }
    matrix = run_probe_matrix(
        parse_probe_spec(manifest),
        library_name="libprobe",
        version=str(state),
        work_dir=root / "clients",
        snapshot=False,
    )
    observed = tuple(_observed(matrix, index) for index in range(len(packs)))
    expected = tuple(
        resolution(state[0], pack, expanded=expanded, base_disjunction=base_disjunction)
        for pack in packs
    )
    if observed != expected:
        raise ValueError(
            f"{compiler} {flag} {state}: expected {expected}, observed {observed}"
        )
    return snapshot, matrix, observed


def replay(
    root: Path,
    compiler: str,
    backend: str,
    edition: str,
    *,
    reduced: bool,
    legacy_ordering: bool = False,
    compound: bool = False,
    base_disjunction: bool = False,
) -> dict[str, object]:
    if legacy_ordering and edition != "c++26":
        raise ValueError("--legacy-ordering is a control for a C++26 compiler")
    expanded = edition == "c++26" and not legacy_ordering
    std = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if std is None:
        raise ValueError(f"{compiler} cannot select {edition}")
    forms = range(COMPOUND_FORMS if compound else FORMS)
    states = tuple(product(forms, (False, True)))
    releases = {
        state: build(
            root / str(i),
            state,
            compiler,
            f"-std={std}",
            backend,
            expanded=expanded,
            compound=compound,
            base_disjunction=base_disjunction,
        )
        for i, state in enumerate(states)
    }
    table = COMPOUND_TABLE if compound else TABLE
    if base_disjunction:
        table = DISJUNCTION_TABLE
    with table.open() as source:
        rows = [
            (old, new, index, before, after)
            for mode, old, new, index, before, after in (
                map(int, row) for row in csv.reader(source)
            )
            if mode == int(expanded) and old in forms and new in forms
        ]
    canonical = [((old, False), (new, False), index) for old, new, index, _, _ in rows]
    reference = list(product(states, states, range(len(PACKS))))

    def observe(row: tuple[State, State, int]) -> tuple[int, int, int, int]:
        old, new, index = row
        return old[0], new[0], releases[old][2][index], releases[new][2][index]

    projection = [observe(row) for row in canonical]
    if projection != [(old, new, before, after) for old, new, _, before, after in rows]:
        raise ValueError("compiler outcomes differ from the exported Lean rows")
    if len(projection) != len(set(projection)) or set(projection) != {
        observe(row) for row in reference
    }:
        raise ValueError("compiler outcomes differ from the Lean projection")

    selected = canonical if reduced else reference
    pairs = {(old, new) for old, new, _ in selected}
    spelling_controls = {((form, False), (form, True)) for form in forms}
    for old, new in sorted(pairs | spelling_controls):
        old_snap, old_probes, before = releases[old]
        new_snap, new_probes, after = releases[new]
        result = compare_snapshots(
            old_snap, new_snap, extra_changes=diff_matrix(old_probes, new_probes)
        )
        static = [
            (c.kind.value, c.symbol)
            for c in result.changes
            if c.kind.value in CONSTRAINT_KINDS
        ]
        expected_static = (
            [("concept_constraint_changed", PREFERRED)] if old[0] != new[0] else []
        )
        rejected = {
            c.symbol
            for c in result.changes
            if c.kind.value == "consumer_probe_rejected"
        }
        expected_rejected = {
            f"driver/{_probe_name(index, first)}"
            for index, (first, second) in enumerate(zip(before, after, strict=True))
            if first in RETURN_TYPES and first != second
        }
        if (
            static != expected_static
            or rejected != expected_rejected
            or (rejected and result.verdict.name != "API_BREAK")
        ):
            raise ValueError(
                (
                    backend,
                    old,
                    new,
                    static,
                    rejected,
                    expected_static,
                    expected_rejected,
                    result.verdict,
                )
            )
    return {
        "compiler": run([compiler, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "fold_expanded_subsumption": expanded,
        "base_disjunction": base_disjunction,
        "standard_heads": (*HEADS, LOGICAL_OPERATOR_HEAD)
        if base_disjunction
        else HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projection,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default="c++26")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--compound-operands", action="store_true")
    parser.add_argument("--base-disjunction", action="store_true")
    parser.add_argument(
        "--legacy-ordering",
        action="store_true",
        help="Check the older overload-ordering behavior in a C++26 compiler",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            args.std,
            reduced=args.reduced,
            legacy_ordering=args.legacy_ordering,
            compound=args.compound_operands,
            base_disjunction=args.base_disjunction,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
