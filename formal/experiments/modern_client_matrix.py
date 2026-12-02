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
from abiforge.model.consumer_witnesses import probe_manifest
from abiforge.model.single_factor_modern import (
    MODERN_HEADERS,
    REPLACEMENT_CLIENTS,
)
from abiforge.run.single_factors import inspect, run

TABLE = Path(__file__).resolve().parents[1] / "fixtures/client_type_matrix.csv"


def scenarios(reduced: bool, preserving: bool):
    if preserving:
        pairs = ((0, 1),) if reduced else product(range(2), repeat=2)
        for old, new in pairs:
            yield old, new, 0, True, True
        return
    with TABLE.open() as table:
        for family, *values in csv.reader(table):
            if family == "array":  # The Lean export's exact-acceptance rule.
                old, new, client, accepts_old, accepts_new, selected = map(int, values)
                if not reduced or selected:
                    yield old, new, client, bool(accepts_old), bool(accepts_new)


def release(root, cc, edit, side, backend):
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    declaration = (edit.before, edit.after)[side]
    header.write_text(declaration + '\nextern "C" int anchor();\n')
    for name, source in edit.include_files:
        (root / name).write_text(source)
    edition = f"c++{edit.since % 100}"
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


def replay(root: Path, cc: str, backend: str, *, reduced: bool):
    for edit in MODERN_HEADERS:
        releases = tuple(
            release(root / f"{edit.name}-{side}", cc, edit, side, backend)
            for side in range(2)
        )
        for old, new, client, before, after in scenarios(reduced, edit.compatible):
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
                edition=edit.since,
                old=old,
                new=new,
                client=client,
                accepts_old=before,
                accepts_new=after,
                header_verdict=baseline.verdict.name,
                with_probes=result.verdict.name,
                attributed=found,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        rows = list(replay(Path(work), args.cc, args.backend, reduced=args.reduced))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
