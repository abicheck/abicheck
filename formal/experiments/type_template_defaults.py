"""Replay template-template defaults against typed clients."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model import variable_concept_template_defaults as variable_concept
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.simple_template_names import STATES, State
from abiforge.model.type_template_defaults import DEFAULTS, HOLDERS, header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import (
    compiler_crashed,
    compiler_diagnostics,
    resolve_driver,
    std_flag_for_driver,
)

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
Selection = tuple[int, int]


def supports_variable_and_concept_templates(root: Path, cc: str, flag: str) -> bool:
    source = "template<template<class> auto V, template<class> concept C> struct S;\n"
    cmd = [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"]
    result = run(cmd, root, source, check=False)
    if result.returncode == 0:
        return True
    if not compiler_crashed(result) and any(
        "template template parameter requires 'class' or 'typename'" in error
        or "expected 'class' or 'typename' before 'auto'" in error
        for error in compiler_diagnostics(result.stderr)
    ):
        return False
    raise ValueError((cmd, source, result.stderr))


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
    *,
    variable_and_concept: bool = False,
) -> tuple[Path, Selection]:
    make_header = variable_concept.header if variable_and_concept else header
    probes = (
        variable_concept.PROBES
        if variable_and_concept
        else tuple(
            tuple(f"__is_same({holder}<>::result, {name}<int>)" for name in DEFAULTS)
            for holder in HOLDERS
        )
    )
    api, library = build_release(root, cc, flag, make_header(state))
    observed = []
    for expressions, expected in zip(probes, state[:2], strict=True):
        accepted = []
        for index, expression in enumerate(expressions):
            result = run(
                [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
                root,
                f'#include "api.hpp"\nstatic_assert({expression});\n',
                check=False,
            )
            if result.returncode == 0:
                accepted.append(index)
            elif (
                result.returncode != 1 or "static assertion failed" not in result.stderr
            ):
                raise ValueError((state, expression, result.stderr))
        if accepted != [expected]:
            raise ValueError((state, expressions, accepted))
        observed.append(accepted[0])
    first, second = observed
    snap = snapshot(
        library,
        [api],
        version=root.name,
        is_cxx=True,
        backend=backend,
        gcc_options=flag,
    )
    if snap.ast_producer != backend:
        raise ValueError((root, snap.ast_producer, backend))
    stored = root / "snapshot.json"
    save_snapshot(snap, stored)
    return stored, (first, second)


def expected_changes(
    old: Selection, new: Selection, *, variable_and_concept: bool = False
) -> list[tuple[str, str, str, str]]:
    holders = variable_concept.HOLDERS if variable_and_concept else HOLDERS
    names = variable_concept.DEFAULTS if variable_and_concept else (DEFAULTS, DEFAULTS)
    return sorted(
        (
            "template_param_default_changed",
            holder,
            repr((choices[before],)),
            repr((choices[after],)),
        )
        for holder, choices, before, after in zip(holders, names, old, new, strict=True)
        if before != after
    )


def compare(
    old: tuple[Path, Selection],
    new: tuple[Path, Selection],
    *,
    variable_and_concept: bool = False,
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(InputSpec(path=old[0]), InputSpec(path=new[0]), depth="headers")
    ).diff
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
    )
    expected = expected_changes(
        old[1], new[1], variable_and_concept=variable_and_concept
    )
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    gaps = [
        note
        for note in diff.analysis_assurance.notes
        if note.startswith("template-parameter defaults")
    ]
    if (diff.verdict.name, findings, gaps) != (verdict, expected, []):
        raise ValueError(
            (old, new, verdict, expected, diff.verdict.name, findings, gaps)
        )
    return dict(verdict=verdict, findings=findings)


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool,
    variable_and_concept: bool = False,
) -> dict[str, object]:
    cc = resolve_driver(cc)
    std = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if std is None:
        raise ValueError(f"{cc} cannot select C++26")
    flag = f"-std={std}"
    if variable_and_concept and not supports_variable_and_concept_templates(
        root, cc, flag
    ):
        raise ValueError(
            f"{cc} does not support C++26 variable and concept template-template "
            "parameters. Select a compiler with --cc, for example clang++-22."
        )
    invalid_inputs = (
        (
            (
                variable_concept.header((0, 0, 0)).replace(
                    "auto V = Small", "auto V = Accepts"
                ),
                "variable template",
            ),
            (
                variable_concept.header((0, 0, 0)).replace(
                    "concept C = Accepts", "concept C = Small"
                ),
                "template argument does not refer to a concept",
            ),
        )
        if variable_and_concept
        else (
            (
                header((0, 0, 1)).replace(
                    "choices::template First", "choices::template NotATemplate"
                ),
                "NotATemplate",
            ),
        )
    )
    for source, diagnostic in invalid_inputs:
        invalid = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            source,
            check=False,
        )
        if (
            invalid.returncode != 1
            or compiler_crashed(invalid)
            or not any(
                diagnostic in error for error in compiler_diagnostics(invalid.stderr)
            )
        ):
            raise ValueError((cc, invalid.stderr))

    releases = {
        state: build(
            root / f"release-{index}",
            cc,
            flag,
            backend,
            state,
            variable_and_concept=variable_and_concept,
        )
        for index, state in enumerate(STATES)
    }
    canonical = {
        answer: state for state, (_, answer) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[a, b], canonical[c, d])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))

    def observe(pairs: list[tuple[State, State]]) -> set[tuple[Selection, Selection]]:
        return {(releases[old][1], releases[new][1]) for old, new in pairs}

    projection = observe(reference)
    if observe(compact) != projection or len(compact) != len(projection):
        raise ValueError("Lean schedule differs from the ordered compiler selections")

    def row(old: State, new: State) -> dict[str, object]:
        return dict(
            old=old,
            new=new,
            **compare(
                releases[old], releases[new], variable_and_concept=variable_and_concept
            ),
        )

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, answer) for state, (_, answer) in releases.items()],
        rows=[row(old, new) for old, new in selection],
        spelling_controls=[
            row(canonical[answer], state)
            for state, (_, answer) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument(
        "--variable-and-concept",
        action="store_true",
        help="use variable and concept template parameters",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-type-template-defaults-") as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            reduced=args.reduced,
            variable_and_concept=args.variable_and_concept,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
