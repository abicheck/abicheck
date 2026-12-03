"""Compare stripped libraries and public headers for the four client-type matrices."""

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.serialization import save_snapshot
from abicheck.workflows.findings import matrix_snapshot_to_json
from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.client_type_matrix import (
    array_client,
    constructor_client,
    noexcept_client,
    variadic_client,
)
from formal.experiments.language_scenarios import TABLE
from formal.experiments.linux_l2_contracts import compile_artifact

# Default policy for stripped ELF plus the public declarations.
# Each pair gives the 0->1 and 1->0 expectations, respectively.
CHANGES = {
    "array": (("BREAKING", "FUNC_PARAMS_CHANGED"), ("BREAKING", "FUNC_PARAMS_CHANGED")),
    "variadic": (
        ("BREAKING", "FUNC_VARIADIC_ADDED"),
        ("BREAKING", "FUNC_VARIADIC_REMOVED"),
    ),
    "noexcept": (
        ("COMPATIBLE", "FUNC_NOEXCEPT_ADDED"),
        ("COMPATIBLE_WITH_RISK", "FUNC_NOEXCEPT_REMOVED"),
    ),
    "constructor": (
        ("COMPATIBLE_WITH_RISK", "CTOR_EXPLICIT_REMOVED"),
        ("API_BREAK", "CTOR_EXPLICIT_ADDED"),
    ),
}


def source_parts(family, api, client, bound):
    if family == "array":
        source = array_client(api, client, outer_bound=bound)
    else:
        generate = {
            "constructor": constructor_client,
            "variadic": variadic_client,
            "noexcept": noexcept_client,
        }[family]
        source = generate(api, client)
    return source.split("\n", 1)


def compare_with_clients(old_path, new_path, old_matrix, new_matrix, report):
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            old_path,
            new_path,
            "--build-info",
            f"old={old_matrix}",
            "--build-info",
            f"new={new_matrix}",
            "-o",
            f"json={report}",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode not in (0, 2, 4):
        raise RuntimeError(proc.stderr)
    data = json.loads(report.read_text())
    report.unlink()
    return data, proc.returncode


def replay(work, cc, cxx):
    @cache
    def artifact(family, api, bound):
        cpp = family in ("constructor", "noexcept")
        driver = cxx if cpp else cc
        directory = work / f"{family}-{api}-{bound}"
        declaration, _ = source_parts(family, api, False, bound)
        if family == "constructor":
            definition = "T::T(int) {}"
        else:
            body = "{}" if family == "noexcept" else "{return 0;}"
            definition = declaration.removesuffix(";") + body
        header, lib = compile_artifact(directory, driver, cpp, declaration, definition)
        spec = parse_probe_spec(
            {
                "name": family,
                "release_root": str(directory),
                "configurations": [
                    {
                        "id": "strict",
                        "compiler": driver,
                        "include_dirs": [str(directory)],
                        "flags": [
                            "-std=c++17" if cpp else "-std=c11",
                            "-pedantic-errors",
                        ],
                    }
                ],
                "probes": [
                    {
                        "name": f"client{i}",
                        "headers": [header.name],
                        "body": source_parts(family, api, bool(i), bound)[1],
                    }
                    for i in range(2)
                ],
            }
        )
        matrix = run_probe_matrix(
            spec,
            library_name="libcase",
            version="1",
            work_dir=directory / "objects",
            snapshot=False,
        )
        matrix_path = directory / "matrix.json"
        matrix_path.write_text(matrix_snapshot_to_json(matrix))
        return header, lib, matrix_path, matrix.results

    @cache
    def extract(family, api, bound, backend):
        header, lib, matrix, results = artifact(
            family, api, bound if family == "array" else 0
        )
        snap = snapshot(
            lib,
            [header],
            version="1",
            is_cxx=family in ("constructor", "noexcept"),
            backend=backend,
            gcc_options=None,
        )
        path = lib.with_name(f"{backend}.json")
        save_snapshot(snap, path)
        return snap, path, matrix, results

    transitions = {}
    with TABLE.with_name("client_type_matrix.csv").open() as fixture:
        for family, *fields in csv.reader(fixture):
            old, new, client, before, after, _ = map(int, fields)
            transitions.setdefault((family, old, new), []).append(
                (client, before, after)
            )
    if set(transitions) != {
        (f, a, b) for f in CHANGES for a in range(2) for b in range(2)
    }:
        raise ValueError("Incomplete client type fixture")
    for (family, old, new), clients in transitions.items():
        expected, kind = ("NO_CHANGE", None) if old == new else CHANGES[family][old]
        expected_kinds = {kind} if kind else set()
        rejected = {
            f"strict/client{i}" for i, before, after in clients if before and not after
        }
        for backend in ("clang", "castxml"):
            a, old_path, old_matrix, old_results = extract(family, old, 3, backend)
            b, new_path, new_matrix, new_results = extract(family, new, 7, backend)
            _judgement = CHECKER.judge(a, b)
            verdict, kinds, _, _ = (
                _judgement.verdict,
                _judgement.kinds,
                _judgement.disclosed,
                _judgement.findings,
            )
            report = work / "compare.json"
            data, exit_code = compare_with_clients(
                old_path, new_path, old_matrix, new_matrix, report
            )
            detected = {
                c["symbol"]
                for c in data["changes"]
                if c["kind"] == "consumer_probe_rejected"
            }
            expected_combined = (
                "API_BREAK" if rejected and expected != "BREAKING" else expected
            )
            observed_clients = [
                [
                    i,
                    int(bool(old_results[i].object_path)),
                    int(bool(new_results[i].object_path)),
                ]
                for i, _, _ in clients
            ]
            expected_report_kinds = {k.lower() for k in expected_kinds}
            if rejected:
                expected_report_kinds.add("consumer_probe_rejected")
            passed = (
                sorted(i for i, _, _ in clients) == [0, 1]
                and observed_clients == [list(client) for client in clients]
                and {c["kind"] for c in data["changes"]} == expected_report_kinds
                and exit_code
                == {"BREAKING": 4, "API_BREAK": 2}.get(expected_combined, 0)
                and (verdict, kinds) == (expected, expected_kinds)
                and rejected == detected
                and data["verdict"] == expected_combined
            )
            yield dict(
                family=family,
                old=old,
                new=new,
                backend=backend,
                verdict=verdict,
                kinds=sorted(kinds),
                clients=observed_clients,
                expected_rejected=sorted(rejected),
                detected_rejected=sorted(detected),
                combined_verdict=data["verdict"],
                exit_code=exit_code,
                passed=passed,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        rows = list(replay(Path(tmp), args.cc, args.cxx))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
    if any(not row["passed"] for row in rows):
        raise SystemExit("Client type comparison mismatch; see output JSON")


if __name__ == "__main__":
    main()
