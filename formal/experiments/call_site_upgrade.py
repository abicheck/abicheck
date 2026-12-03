"""Run old and rebuilt C++ clients against changes in call-site behavior."""

import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.call_site_upgrade import CALLS, client, library
from formal.experiments.language_scenarios import TABLE
from formal.experiments.linux_l2_contracts import compile_artifact


def replay(root, family, cases, cxx):
    forms = list(cases)
    source = client(family, forms)
    artifacts = []
    for updated in (False, True):
        directory = root / f"{family}-{int(updated)}"
        header, lib = compile_artifact(
            directory, cxx, True, *library(family, updated), standard="c++17"
        )
        exe = directory / "client"
        subprocess.run(
            [
                cxx,
                "-std=c++17",
                "-pedantic-errors",
                "-x",
                "c++",
                "-",
                "-L.",
                "-lcase",
                "-o",
                exe,
            ],
            cwd=directory,
            input=source,
            text=True,
            check=True,
        )
        artifacts.append((header, lib, exe))

    observations = {}
    for label, built, loaded in (
        ("baseline", 0, 0),
        ("old_client_new_library", 0, 1),
        ("rebuilt", 1, 1),
    ):
        directory = artifacts[loaded][1].parent
        search = os.pathsep.join(
            filter(None, (str(directory), os.getenv("LD_LIBRARY_PATH")))
        )
        output = subprocess.check_output(
            [artifacts[built][2]],
            env={**os.environ, "LD_LIBRARY_PATH": search},
            text=True,
            timeout=10,
        )
        actual = list(map(int, output.split()))
        expected = [100 * (1 + loaded) + cases[f][built] for f in forms]
        if actual != expected:
            raise ValueError((family, label, forms, actual, expected))
        observations[label] = dict(zip(forms, actual, strict=True))

    for backend in ("clang", "castxml"):
        snaps = [
            snapshot(
                lib,
                [header],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options=None,
            )
            for header, lib, _ in artifacts
        ]
        _judgement = CHECKER.judge(*snaps)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        if family == "virtual":
            correct = verdict == "COMPATIBLE" and [
                (f.kind, f.symbol, f.old_value, f.new_value) for f in findings
            ] == [("PARAM_DEFAULT_VALUE_CHANGED", "_ZN4Base1fEi", "3", "7")]
        elif family == "adl":
            correct = verdict == "COMPATIBLE" and any(
                f.kind == "HIDDEN_FRIEND_ADDED"
                and f.symbol == "_ZN3api4pickERKNS_4ItemE"
                for f in findings
            )
        elif family == "constructor":
            # Frontends may identify constructors by an Itanium symbol or a
            # synthetic declaration ID. Both must name the new list constructor.
            correct = verdict == "COMPATIBLE_WITH_RISK" and any(
                f.kind == "FUNC_ADDED"
                and "initializer_list" in f.symbol
                and f.new_value == "T"
                for f in findings
            )
        else:
            raise ValueError(family)
        yield dict(
            passed=correct,
            family=family,
            backend=backend,
            observations=observations,
            verdict=verdict,
            findings=[(f.kind, f.symbol, f.old_value, f.new_value) for f in findings],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    driver = shutil.which(args.cxx)
    if not driver:
        parser.error(f"missing compiler {args.cxx}")
    cxx = str(Path(driver).absolute())
    cases = {}
    seen = set()
    with TABLE.with_name("call_site_upgrade.csv").open() as fixture:
        for family, form, old, new, selected in csv.reader(fixture):
            if (family, form) in seen:
                raise ValueError(f"duplicate call-site row: {family}/{form}")
            seen.add((family, form))
            if not args.reduced or int(selected):
                cases.setdefault(family, {})[form] = int(old), int(new)
    if seen != {
        (family, form) for family, forms in CALLS.items() for form in forms
    } or set(cases) != set(CALLS):
        raise ValueError("incomplete call-site fixture")
    with tempfile.TemporaryDirectory() as tmp:
        rows = [
            row
            for family, forms in cases.items()
            for row in replay(Path(tmp), family, forms, cxx)
        ]
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
    if not all(row["passed"] for row in rows):
        raise SystemExit("Call-site checker mismatch; see output JSON")


if __name__ == "__main__":
    main()
