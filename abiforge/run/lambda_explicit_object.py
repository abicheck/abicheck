"""Validate the pointer contract of direct lambda aliases with explicit objects."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_explicit_object import (
    ALIAS,
    CLIENTS,
    HEADS,
    KINDS,
    POINTER_FORMS,
    Form,
    Variant,
    accepts,
    header,
)
from abiforge.run.lambda_static import EDITIONS, build_release
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_explicit_object.csv"
)


def build(
    root: Path, cc: str, flag: str, backend: str, state: Variant
) -> tuple[AbiSnapshot, tuple[bool, ...]]:
    form, alternate = state
    api, library = build_release(root, cc, flag, header(form, alternate))
    observed = []
    for index, source in enumerate(CLIENTS):
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n#include <type_traits>\n' + source + "\n",
            check=False,
        )
        accepted = result.returncode == 0
        if accepted != accepts(form, index) or (
            not accepted
            and (
                result.returncode != 1 or "static assertion failed" not in result.stderr
            )
        ):
            raise ValueError(
                f"{state} client {index}: unexpected result: {result.stderr}"
            )
        observed.append(accepted)

    snapshot = inspect(library, api, backend, [flag])
    if snapshot.lambda_call_kinds != {
        ALIAS: KINDS[form],
        "unchanged::Callback": "member",
    }:
        raise ValueError(
            f"{backend} {state}: wrong lambda call forms {snapshot.lambda_call_kinds}"
        )
    return snapshot, tuple(observed)


def _check(
    backend: str, old: AbiSnapshot, new: AbiSnapshot, before: Form, after: Form
) -> None:
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [
        (f.symbol, f.old_value, f.new_value)
        for f in findings
        if f.kind == "TYPEDEF_BASE_CHANGED"
        and (f.old_value in POINTER_FORMS or f.new_value in POINTER_FORMS)
    ]
    expected = (
        []
        if before == after
        else [("Callback", POINTER_FORMS[before], POINTER_FORMS[after])]
    )
    if exact != expected or (expected and verdict not in {"API_BREAK", "BREAKING"}):
        raise ValueError(
            f"{backend} {before.name} -> {after.name}: {verdict} {exact}; expected {expected}"
        )


def check_cxx20_rejects_explicit_object(root: Path, cc: str, source: str) -> None:
    older = run(
        [cc, "-std=c++20", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        source,
        check=False,
    )
    if older.returncode != 1 or not any(
        "error:" in line
        and "explicit object" in line
        and ("c++23" in line.lower() or "c++2b" in line.lower())
        for line in older.stderr.splitlines()
    ):
        raise ValueError(
            f"expected strict C++20 rejection of an explicit object: {older.stderr}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    check_cxx20_rejects_explicit_object(root, cc, header(Form.EXPLICIT_OBJECT, False))
    variants = tuple(product(Form, (False, True)))
    releases = {
        state: build(root / f"release-{i}", cc, f"-std={standard}", backend, state)
        for i, state in enumerate(variants)
    }
    with TABLE.open() as source:
        canonical = [
            ((Form(old), False), (Form(new), False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(variants, variants, range(len(CLIENTS))))
    selected = canonical if reduced else reference

    def observe(row: tuple[Variant, Variant, int]) -> tuple[Form, Form, bool, bool]:
        old, new, client = row
        return old[0], new[0], releases[old][1][client], releases[new][1][client]

    projected = [observe(row) for row in canonical]
    if set(projected) != {observe(row) for row in reference} or len(
        set(projected)
    ) != len(projected):
        raise ValueError("compiler outcomes differ from the Lean projection")
    pairs = sorted({(old, new) for old, new, _ in selected})
    for old, new in pairs:
        _check(backend, releases[old][0], releases[new][0], old[0], new[0])
    for form in Form:
        _check(backend, releases[form, False][0], releases[form, True][0], form, form)
        _check(backend, releases[form, True][0], releases[form, False][0], form, form)
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "cxx20_rejects_explicit_object": True,
        "compact_rows": projected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
