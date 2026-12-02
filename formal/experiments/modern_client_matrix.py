"""Replay the certified client-acceptance matrices for selected C++14–20 rules."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from dataclasses import replace
from itertools import product
from pathlib import Path

from abicheck.diff_build_config import diff_matrix
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.consumer_witnesses import probe_manifest
from abiforge.model.single_factor_modern import (
    MODERN_HEADERS,
    REPLACEMENT_CLIENTS,
)
from abiforge.model.single_factor_requirements import MONOTONE_CLIENT_EDITS
from abiforge.model.single_factors import applies_in
from abiforge.run.single_factors import DRAFT, grammar_inventory, inspect, run

TABLE = Path(__file__).resolve().parents[1] / "fixtures/client_type_matrix.csv"


def scenarios(reduced: bool, preserving: bool, permits_strict: bool = False):
    if preserving:
        pairs = ((0, 1),) if reduced else product(range(2), repeat=2)
        for old, new in pairs:
            yield old, new, 0, True, True
        return
    # The Lean export names these instances of monotone and exact acceptance.
    rule = "noexcept" if permits_strict else "array"
    with TABLE.open() as table:
        for family, *values in csv.reader(table):
            if family == rule:
                old, new, client, accepts_old, accepts_new, selected = map(int, values)
                if not reduced or selected:
                    if permits_strict:
                        # Lean labels restrictive/common as 0; Forge starts with
                        # the permissive release and its strict baseline client.
                        old, new, client = 1 - old, 1 - new, 1 - client
                    yield old, new, client, bool(accepts_old), bool(accepts_new)


def release(root, cc, edit, side, backend, edition):
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    declaration = (edit.before, edit.after)[side]
    header.write_text(declaration + '\nextern "C" int anchor();\n')
    for name, source in edit.include_files:
        (root / name).write_text(source)
    flags = [f"-std={edition}", f"-I{root}"]
    run(
        [
            cc,
            *flags,
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        root,
        '#include "api.hpp"\nint anchor() { return 0; }\n',
    )
    manifest = probe_manifest(edit, root, standard=edition)
    clients = [edit.client]
    if not edit.compatible:
        clients.append(REPLACEMENT_CLIENTS[edit.name])
    manifest["probes"] = [
        {"name": f"client{client}", "headers": [header.name], "body": body}
        for client, body in enumerate(clients)
    ]
    matrix = run_probe_matrix(
        parse_probe_spec(manifest),
        library_name="libprobe",
        version=str(side),
        work_dir=root / "probes",
        snapshot=False,
    )
    snap = inspect(library, header, backend, flags)
    if not snap.from_headers or snap.ast_producer != backend:
        raise RuntimeError(f"{edit.name}: {backend} header evidence unavailable")
    return snap, matrix


def selected_client(matrix, client, accepted):
    results = [r for r in matrix.results if r.probe_id == f"client{client}"]
    if {r.configuration_id for r in results} != {"gcc", "clang"}:
        raise ValueError(f"Incorrect compiler coverage for client {client}")
    for result in results:
        if accepted:
            matches = bool(result.object_path) and result.error is None
        else:
            matches = not result.object_path and bool(
                result.error and result.error.startswith("compilation failed (rc=1):")
            )
        if not matches:
            raise ValueError((matrix.spec_name, matrix.version, result))
    return replace(matrix, results=results)


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool,
    edition=None,
    edits=MODERN_HEADERS,
):
    for edit in edits:
        standard = edition or f"c++{edit.since % 100}"
        releases = tuple(
            release(root / f"{edit.name}-{side}", cc, edit, side, backend, standard)
            for side in range(2)
        )
        permits_strict = edit.name in MONOTONE_CLIENT_EDITS
        for old, new, client, before, after in scenarios(
            reduced, edit.compatible, permits_strict
        ):
            before_snap, before_matrix = releases[old]
            after_snap, after_matrix = releases[new]
            observed_old = selected_client(before_matrix, client, before)
            observed_new = selected_client(after_matrix, client, after)
            baseline = compare_snapshots(before_snap, after_snap)
            result = compare_snapshots(
                before_snap,
                after_snap,
                extra_changes=diff_matrix(observed_old, observed_new),
            )
            found = sorted(
                c.symbol
                for c in result.changes
                if c.kind.value == "consumer_probe_rejected"
            )
            expected = (
                [f"{compiler}/client{client}" for compiler in ("clang", "gcc")]
                if before and not after
                else []
            )
            if found != expected or (
                expected and result.verdict.name not in {"BREAKING", "API_BREAK"}
            ):
                raise ValueError((edit.name, old, new, client, found, result.verdict))
            if edit.compatible and result.verdict.name != "NO_CHANGE":
                raise ValueError((edit.name, old, new, result.verdict))
            yield dict(
                rule=edit.grammar,
                edit=edit.name,
                edition=STANDARD_BY_NAME[standard].year,
                producer=cc,
                backend=backend,
                old=old,
                new=new,
                client=client,
                accepts_old=before,
                accepts_new=after,
                header_verdict=baseline.verdict.name,
                header_findings=sorted(
                    [c.kind.value, c.symbol] for c in baseline.changes
                ),
                with_probes=result.verdict.name,
                attributed=found,
            )


def audit_schedules(reference, compact, *, edition=None, edits=MODERN_HEADERS):
    """Check both row sets against Lean and compare the retained observations."""
    expected = ({}, {})
    for edit in edits:
        year = STANDARD_BY_NAME[edition].year if edition else edit.since
        for reduced, schedule in enumerate(expected):
            for o, n, c, before, after in scenarios(
                bool(reduced), edit.compatible, edit.name in MONOTONE_CLIENT_EDITS
            ):
                schedule[year, edit.name, o, n, c] = edit.grammar, before, after

    indexed = []
    profiles = set()
    for rows, schedule in zip((reference, compact), expected, strict=True):
        observed = {}
        for row in rows:
            key = tuple(
                row[field] for field in ("edition", "edit", "old", "new", "client")
            )
            outcome = row["rule"], row["accepts_old"], row["accepts_new"]
            if key in observed or schedule.get(key) != outcome:
                raise ValueError(f"Unexpected, duplicate or incorrect scenario: {key}")
            observed[key] = row
            profiles.add((row["producer"], row["backend"]))
        if observed.keys() != schedule.keys():
            raise ValueError(
                f"Missing scenarios: {sorted(schedule.keys() - observed.keys())}"
            )
        indexed.append(observed)

    if len(profiles) != 1:
        raise ValueError(
            f"Expected one matching compiler and frontend profile: {profiles}"
        )
    full, reduced = indexed
    if mismatches := sorted(key for key, row in reduced.items() if row != full[key]):
        raise ValueError(f"Retained observations changed: {mismatches}")
    inventory = grammar_inventory()
    for standard, entry in inventory.items():
        year = STANDARD_BY_NAME[standard].year
        entry["verified_heads"] = sorted(
            {row["rule"] for row in full.values() if row["edition"] == year}
        )
        entry["reduced_heads"] = sorted(
            {row["rule"] for row in reduced.values() if row["edition"] == year}
        )
    producer, backend = profiles.pop()
    return dict(
        producer=producer,
        backend=backend,
        observation="client acceptance, static header findings, probe attribution and verdicts",
        reference=len(full),
        retained=len(reduced),
        editions=inventory,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--std", choices=tuple(DRAFT)[1:])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reduced", action="store_true")
    mode.add_argument(
        "--audit-schedules", nargs=2, type=Path, metavar=("REFERENCE", "COMPACT")
    )
    args = parser.parse_args()
    edits = tuple(
        edit
        for edit in MODERN_HEADERS
        if not args.std or applies_in(edit, STANDARD_BY_NAME[args.std].year)
    )
    if args.audit_schedules:
        reference, compact = (
            json.loads(path.read_text()) for path in args.audit_schedules
        )
        result = audit_schedules(reference, compact, edition=args.std, edits=edits)
    else:
        with tempfile.TemporaryDirectory() as work:
            result = list(
                replay(
                    Path(work),
                    args.cc,
                    args.backend,
                    reduced=args.reduced,
                    edition=args.std,
                    edits=edits,
                )
            )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
