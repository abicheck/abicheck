"""Compare a previously linked C++17 client with a rebuilt client for the same call."""

import argparse
import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.serialization import save_snapshot
from abicheck.workflows.findings import matrix_snapshot_to_json
from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.overload_upgrade import client, library
from formal.experiments.client_type_checker import compare_with_clients
from formal.experiments.language_scenarios import TABLE
from formal.experiments.linux_l2_contracts import compile_artifact


def build(directory, edit, release, args, cxx):
    header, lib = compile_artifact(directory, cxx, True, *library(edit, release))
    spec = parse_probe_spec(
        {
            "name": "overload",
            "release_root": str(directory),
            "configurations": [
                {
                    "id": "cpp17",
                    "compiler": cxx,
                    "include_dirs": [str(directory)],
                    "flags": ["-std=c++17", "-pedantic-errors"],
                }
            ],
            "probes": [
                {"name": arg, "headers": [header.name], "body": client(arg)}
                for arg in args
            ],
        }
    )
    matrix = run_probe_matrix(
        spec,
        library_name="libcase",
        version=str(release),
        work_dir=directory / "objects",
        snapshot=False,
    )
    path = directory / "matrix.json"
    path.write_text(matrix_snapshot_to_json(matrix))
    binaries = {}
    for probe in matrix.results:
        if probe.object_path:
            exe = directory / probe.probe_id
            subprocess.run(
                [cxx, probe.object_path, "-L", directory, "-lcase", "-o", exe],
                check=True,
            )
            binaries[probe.probe_id] = exe
        elif not probe.error or "ambiguous" not in probe.error:
            raise RuntimeError(probe.error)
    return header, lib, path, binaries


def execute(exe, directory):
    search_path = os.pathsep.join(
        filter(None, [str(directory), os.environ.get("LD_LIBRARY_PATH")])
    )
    return int(
        subprocess.check_output(
            [exe], env={**os.environ, "LD_LIBRARY_PATH": search_path}, timeout=10
        )
    )


def replay(directory, edit, expected, cxx):
    old = directory / "old"
    new = directory / "new"
    h1, lib1, m1, clients1 = build(old, "identity", 1, expected, cxx)
    h2, lib2, m2, clients2 = build(new, edit, 2, expected, cxx)
    witnesses = {}
    for arg, overload in expected.items():
        observed = (
            execute(clients1[arg], old),
            execute(clients1[arg], new),
            execute(clients2[arg], new) if arg in clients2 else None,
        )
        wanted = (11, 21, 20 + overload if overload else None)
        if observed != wanted:
            raise ValueError((edit, arg, observed, wanted))
        witnesses[arg] = dict(
            baseline=observed[0],
            old_client_new_library=observed[1],
            rebuilt=observed[2],
        )
    rejected = {f"cpp17/{arg}" for arg, overload in expected.items() if not overload}
    for backend in ("clang", "castxml"):
        snaps = [
            snapshot(
                lib, [h], version="1", is_cxx=True, backend=backend, gcc_options=None
            )
            for lib, h in ((lib1, h1), (lib2, h2))
        ]
        _judgement = CHECKER.judge(*snaps)
        verdict, kinds, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        paths = [d / f"{backend}.json" for d in (old, new)]
        for snap, path in zip(snaps, paths, strict=True):
            save_snapshot(snap, path)
        report, code = compare_with_clients(*paths, m1, m2, directory / "compare.json")
        detected = {
            c["symbol"]
            for c in report["changes"]
            if c["kind"] == "consumer_probe_rejected"
        }
        header_expected = "NO_CHANGE" if edit == "identity" else "COMPATIBLE_WITH_RISK"
        header_ok = (
            not kinds
            if edit == "identity"
            else any(
                f.kind == "OVERLOAD_ADDED" and f.symbol == "_Z1fl" for f in findings
            )
        )
        passed = (
            header_ok
            and verdict == header_expected
            and detected == rejected
            and report["verdict"] == ("API_BREAK" if rejected else header_expected)
            and code == (2 if rejected else 0)
        )
        yield dict(
            edit=edit,
            backend=backend,
            witnesses=witnesses,
            header_verdict=verdict,
            kinds=sorted(kinds),
            verdict=report["verdict"],
            rejected=sorted(detected),
            exit_code=code,
            passed=passed,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--reduced", action="store_true")
    options = parser.parse_args()
    cases = {}
    with TABLE.with_name("overload_upgrade.csv").open() as fixture:
        for edit, arg, outcome, selected in csv.reader(fixture):
            if not options.reduced or int(selected):
                cases.setdefault(edit, {})[arg] = int(outcome)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for edit, expected in cases.items():
            directory = Path(tmp) / edit
            directory.mkdir()
            rows.extend(replay(directory, edit, expected, options.cxx))
    options.output.write_text(json.dumps(rows, indent=2) + "\n")
    if not rows or not all(row["passed"] for row in rows):
        raise SystemExit("Overload comparison mismatch; see output JSON")


if __name__ == "__main__":
    main()
