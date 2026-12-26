"""Linux Itanium ABI virtual dispatch through a secondary base."""

import os
import subprocess

from abiforge.model.secondary_adjustment import ADJUSTMENT_CLIENT, adjustment_library
from formal.experiments.linux_l2_contracts import compile_artifact


def secondary_dispatch(cxx, work):
    artifacts = {}
    for order in ("ab", "ba"):
        directory = work / order
        members = " ".join(f"virtual int {name}();" for name in order)
        header = (
            "struct Left { virtual int left(); };\n"
            f"struct Right {{ {members} }};\n"
            "struct Both : Left, Right { int marker; Both(); int a() override; int b() override; };\n"
            'extern "C" Right* get();'
        )
        body = """
int Left::left() { return 1; }
int Right::a() { return 2; }
int Right::b() { return 3; }
Both::Both() : marker(40) {}
int Both::a() { return marker + 1; }
int Both::b() { return marker + 2; }
extern "C" Right* get() { static Both obj; return &obj; }
"""
        artifact = compile_artifact(directory, cxx, True, header, body)
        client = directory / "client"
        subprocess.run(
            [cxx, "-O2", "-x", "c++", "-", "-L.", "-lcase", "-o", client],
            cwd=directory,
            check=True,
            text=True,
            input='#include "api.hpp"\nextern "C" int printf(const char*, ...);\n'
            'int main(){Right* p=get(); int a=p->a(); int b=p->b(); printf("%d %d", a, b);}',
        )
        artifacts[order] = artifact, client
    for old in artifacts:
        for new in artifacts:
            library = artifacts[new][0][1]
            env = dict(os.environ)
            env["LD_LIBRARY_PATH"] = os.pathsep.join(
                filter(None, (str(library.parent), env.get("LD_LIBRARY_PATH")))
            )
            observed = subprocess.check_output(
                [artifacts[old][1]], env=env, text=True, timeout=10
            )
            expected = "41 42" if old == new else "42 41"
            yield (
                dict(
                    family="secondary-base",
                    old=old,
                    new=new,
                    clients=[dict(actual=observed, expected=expected)],
                ),
                artifacts[old][0],
                artifacts[new][0],
            )


def adjustment_cases(cxx, work):
    artifacts = {}
    for words in (1, 3):
        directory = work / f"left-{words}"
        artifact = compile_artifact(directory, cxx, True, *adjustment_library(words))
        exe = directory / "client"
        subprocess.run(
            [cxx, "-std=c++17", "-O2", "-x", "c++", "-", "-L.", "-lcase", "-o", exe],
            cwd=directory,
            input=ADJUSTMENT_CLIENT,
            text=True,
            check=True,
        )
        artifacts[words] = artifact, exe
    for old, (before, client) in artifacts.items():
        for new, (after, _) in artifacts.items():
            search = os.pathsep.join(
                filter(None, (str(after[1].parent), os.getenv("LD_LIBRARY_PATH")))
            )
            actual = subprocess.check_output(
                [client],
                text=True,
                timeout=10,
                env={**os.environ, "LD_LIBRARY_PATH": search},
            )
            yield old, new, before, after, actual


def matches(old, new, verdict, findings):
    if old == new:
        return verdict == "NO_CHANGE" and not findings
    # An override of the second base's virtual also has a slot in the primary
    # table of ``Both``, after ``Left``'s (Itanium C++ ABI 2.5.2).
    left = "_ZN4Left4leftEv"
    tables = {
        "Right": tuple([f"_ZN5Right1{name}Ev" for name in side] for side in (old, new)),
        "Both": tuple(
            [left, *(f"_ZN4Both1{name}Ev" for name in side)] for side in (old, new)
        ),
    }
    expected = []
    for owner, (before, after) in tables.items():
        expected.append((owner, ", ".join(before), ", ".join(after)))
        expected.extend(
            (symbol, f"position {i}", f"position {after.index(symbol)}")
            for i, symbol in enumerate(before)
            if after.index(symbol) != i
        )
    rows = [
        (f.symbol, f.old_value, f.new_value)
        for f in findings
        if f.kind == "TYPE_VTABLE_CHANGED"
    ]
    return verdict == "BREAKING" and sorted(rows) == sorted(expected)


def main():
    import argparse
    import csv
    import json
    import shutil
    import tempfile
    from collections import Counter
    from functools import cache
    from pathlib import Path
    from unittest.mock import patch

    from abiforge.checkers.abicheck import CHECKER, snapshot

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    driver = shutil.which(args.cxx)
    if not driver:
        parser.error(f"missing compiler {args.cxx}")
    driver = str(Path(driver).absolute())
    root = Path(__file__).resolve().parents[2]
    with (root / "abiforge/receipts/fragments/cells.csv").open() as stream:
        cells = [
            r for r in csv.DictReader(stream) if r["evidence"] == "headers.stripped"
        ]
    reasons = Counter(r["undecided"] for r in cells if r["unknown"] == "True")
    report = {
        "historical_fragment_cells": len(cells),
        "unknown_by_reason": dict(reasons),
        "dispatch": [],
    }
    failures = []
    with tempfile.TemporaryDirectory() as temp:

        @cache
        def extract(header, library, backend):
            return snapshot(
                library,
                [header],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options=None,
            )

        for case, before, after in secondary_dispatch(driver, Path(temp)):
            old, new = case["old"], case["new"]
            for backend in ("castxml", "clang"):
                a, b = extract(*before, backend), extract(*after, backend)
                _judgement = CHECKER.judge(a, b)
                verdict, _, _, findings = (
                    _judgement.verdict,
                    _judgement.kinds,
                    _judgement.disclosed,
                    _judgement.findings,
                )
                correct = matches(old, new, verdict, findings)
                with patch(
                    "abicheck.diff_types_vtable._moved_entries", return_value=[]
                ):
                    _judgement = CHECKER.judge(a, b)
                    mutated, _, _, mutant_findings = (
                        _judgement.verdict,
                        _judgement.kinds,
                        _judgement.disclosed,
                        _judgement.findings,
                    )
                killed = not matches(old, new, mutated, mutant_findings)
                witness = case["clients"][0]
                row = dict(
                    old=old,
                    new=new,
                    backend=backend,
                    witness=witness,
                    verdict=verdict,
                    exact_match=correct,
                    mutant_killed=killed,
                )
                report["dispatch"].append(row)
                if (
                    not correct
                    or killed != (old != new)
                    or witness["actual"] != witness["expected"]
                ):
                    failures.append(row)
        report["adjustments"] = []
        for old, new, before, after, actual in adjustment_cases(driver, Path(temp)):
            for backend in ("castxml", "clang"):
                _judgement = CHECKER.judge(
                    extract(*before, backend), extract(*after, backend)
                )
                verdict, kinds, _, findings = (
                    _judgement.verdict,
                    _judgement.kinds,
                    _judgement.disclosed,
                    _judgement.findings,
                )
                expected = f"{int(old == new)} 1 1 1 1"
                layout = [(f.kind, f.symbol) for f in findings if "SIZE" in f.kind]
                correct = (
                    (verdict == "NO_CHANGE" and not kinds)
                    if old == new
                    else verdict == "BREAKING"
                    and ("TYPE_SIZE_CHANGED", "Left") in layout
                )
                row = dict(
                    old=old,
                    new=new,
                    backend=backend,
                    actual=actual,
                    expected=expected,
                    layout=layout,
                    verdict=verdict,
                )
                report["adjustments"].append(row)
                if actual != expected or not correct:
                    failures.append(row)
    if {(r["old"], r["new"], r["backend"]) for r in report["dispatch"]} != {
        (a, b, f)
        for a in ("ab", "ba")
        for b in ("ab", "ba")
        for f in ("castxml", "clang")
    }:
        failures.append("incomplete secondary-base matrix")
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    if failures:
        raise SystemExit(str(failures))


if __name__ == "__main__":
    main()
