"""Replay the Lean schedule for C++20 constraint subsumption and selection."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from pathlib import Path

from abicheck.diff_build_config import diff_matrix
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.model.constraint_overload import client, header
from abiforge.run.single_factors import inspect, run

TABLE = Path(__file__).resolve().parents[1] / "fixtures/constraint_overload.csv"
TYPES = {1: "int", 2: "long"}
REJECTIONS = {0: "no matching function", 3: "ambiguous"}


def build(root, release, cc, edition, backend, sizes):
    root.mkdir()
    api = root / "api.hpp"
    lib = root / "libprobe.so"
    api.write_text(header(release))
    flags = [f"-std={edition}", "-pedantic-errors", f"-I{root}"]
    run(
        [cc, *flags, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", lib],
        root,
        '#include "api.hpp"\nint anchor() { return 0; }\n',
    )
    snapshot = inspect(lib, api, backend, flags)
    if not snapshot.from_headers or snapshot.ast_producer != backend:
        raise ValueError(f"Release {release}: {backend} header evidence unavailable")
    manifest = {
        "name": "constraint-overload",
        "release_root": str(root),
        "configurations": [
            {
                "id": name,
                "compiler": compiler,
                "flags": [f"-std={edition}", "-pedantic-errors"],
                "include_dirs": [str(root)],
            }
            for name, compiler in (("gcc", "g++"), ("clang", "clang++"))
        ],
        "probes": [
            {
                "name": f"size{size}",
                "headers": [api.name],
                "body": client(size, TYPES.get(old)),
            }
            for size, old in sorted(sizes.items())
        ],
    }
    matrix = run_probe_matrix(
        parse_probe_spec(manifest),
        library_name="libprobe",
        version=str(release),
        work_dir=root / "clients",
        snapshot=False,
    )
    return snapshot, matrix


def check_call(root, edition, compiler, size, expected):
    built = run(
        [
            compiler,
            f"-std={edition}",
            "-pedantic-errors",
            "-I.",
            "-x",
            "c++",
            "-fsyntax-only",
            "-",
        ],
        root,
        '#include "api.hpp"\n' + client(size, TYPES.get(expected)),
        check=False,
    )
    if expected in TYPES:
        valid = built.returncode == 0
    else:
        valid = built.returncode == 1 and REJECTIONS[expected] in built.stderr.lower()
    if not valid:
        raise ValueError((root.name, compiler, size, expected, built.stderr))


def replay(root: Path, cc: str, backend: str, edition: str, *, reduced: bool):
    with TABLE.open() as file:
        cases = [
            tuple(map(int, row))
            for row in csv.reader(file)
            if not reduced or row[-1] == "1"
        ]
    sizes = {size: old for _, size, old, _, _ in cases}
    before, old_matrix = build(root / "0", 0, cc, edition, backend, sizes)
    for release in (0, 1, 2):
        edits = [
            (size, old, new)
            for version, size, old, new, _ in cases
            if version == release
        ]
        after, new_matrix = (
            (before, old_matrix)
            if release == 0
            else build(
                root / str(release),
                release,
                cc,
                edition,
                backend,
                {size: old for size, old, _ in edits},
            )
        )
        static = compare_snapshots(before, after)
        header_findings = sorted((c.kind.value, c.symbol) for c in static.changes)
        # Another concept is another constraint; a larger bound only tightens it.
        kind = {1: "concept_constraint_changed", 2: "concept_tightened"}.get(release)
        expected_static = [(kind, "Preferred")] if kind else []
        if header_findings != expected_static:
            raise ValueError((backend, release, header_findings, expected_static))
        result = compare_snapshots(
            before, after, extra_changes=diff_matrix(old_matrix, new_matrix)
        )
        rejected = {
            c.symbol
            for c in result.changes
            if c.kind.value == "consumer_probe_rejected"
        }
        expected_rejected = {
            f"{compiler}/size{size}"
            for size, old, new in edits
            if old in TYPES and old != new
            for compiler in ("gcc", "clang")
        }
        verdict = "API_BREAK" if expected_rejected else "NO_CHANGE"
        if rejected != expected_rejected or result.verdict.name != verdict:
            raise ValueError(
                (backend, release, rejected, result.verdict, expected_rejected, verdict)
            )
        for size, old, new in edits:
            for compiler in ("g++", "clang++"):
                check_call(root / str(release), edition, compiler, size, new)
            yield dict(
                release=release,
                size=size,
                old=old,
                new=new,
                header_findings=header_findings,
                attributed=sorted(
                    name for name in rejected if name.endswith(f"/size{size}")
                ),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--std", choices=("c++20", "c++23"), default="c++20")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        rows = list(
            replay(Path(work), args.cc, args.backend, args.std, reduced=args.reduced)
        )
    args.output.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
