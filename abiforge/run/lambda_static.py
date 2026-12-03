"""Check static lambda pointer categories with compilers, snapshots, and Lean."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Mapping
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.lambda_static import (
    ALIAS,
    CATEGORIES,
    CLIENTS,
    CONST_CLIENT,
    HEADS,
    accepts,
    header,
)
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/lambda_static.csv"
EDITIONS = ("c++23", "c++26")
State = tuple[bool, bool]
Outcome = tuple[bool, ...]


def build_release(
    root: Path,
    cc: str,
    flag: str,
    contents: str,
    *,
    pedantic: bool = True,
    resources: Mapping[str, bytes] | None = None,
) -> tuple[Path, Path]:
    root.mkdir()
    for name, content in (resources or {}).items():
        (root / name).write_bytes(content)
    api, library = root / "api.hpp", root / "libprobe.so"
    api.write_text(contents, encoding="utf-8")
    run(
        [
            cc,
            flag,
            *(["-pedantic-errors"] if pedantic else []),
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
        '#include "api.hpp"\nint anchor() { return 42; }\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != {"anchor"}:
        raise ValueError(f"{root}: expected only the stable export")
    return api, library


def build(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> tuple[AbiSnapshot, Outcome]:
    static, alternate = state
    api, library = build_release(root, cc, flag, header(static, alternate))
    invoke = [cc, flag, "-pedantic-errors"]

    observed = []
    for index, source in enumerate((*CLIENTS, CONST_CLIENT)):
        result = run(
            [*invoke, "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n#include <type_traits>\n' + source + "\n",
            check=False,
        )
        const_client = index == len(CLIENTS)
        expected = (static or not alternate) if const_client else accepts(static, index)
        accepted = result.returncode == 0
        if accepted != expected or (
            result.returncode != 0
            and (
                result.returncode != 1
                or (not const_client and "static assertion failed" not in result.stderr)
                or (
                    const_client
                    and not any(
                        "error:" in line
                        and (
                            "no match" in line
                            or "not marked const" in line
                            or "no matching" in line
                            or "discards qualifiers" in line
                        )
                        for line in result.stderr.splitlines()
                    )
                )
            )
        ):
            raise ValueError(
                f"{state} {index}: unexpected compiler result: {result.stderr}"
            )
        observed.append(accepted)

    snapshot = inspect(library, api, backend, [flag])
    if snapshot.lambda_call_static != {ALIAS: static, "unchanged::Callback": False}:
        raise ValueError(
            f"{backend} {state}: wrong lambda alias facts {snapshot.lambda_call_static}"
        )
    return snapshot, tuple(observed)


def _check(
    backend: str, old: AbiSnapshot, new: AbiSnapshot, before: bool, after: bool
) -> None:
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [
        (f.kind, f.symbol, f.old_value, f.new_value)
        for f in findings
        if f.kind == "TYPEDEF_BASE_CHANGED"
        and (f.old_value in CATEGORIES or f.new_value in CATEGORIES)
    ]
    wanted = (
        []
        if before == after
        else [
            ("TYPEDEF_BASE_CHANGED", "Callback", CATEGORIES[before], CATEGORIES[after])
        ]
    )
    if exact != wanted or (
        before != after and verdict not in {"API_BREAK", "BREAKING"}
    ):
        raise ValueError(
            f"{backend} {before} -> {after}: {verdict} {exact}; expected {wanted}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    older = run(
        [cc, "-std=c++20", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        header(True, False),
        check=False,
    )
    if older.returncode != 1 or not any(
        "error:" in line
        and "static" in line
        and ("c++23" in line.lower() or "c++2b" in line.lower())
        for line in older.stderr.splitlines()
    ):
        raise ValueError(
            f"expected strict C++20 rejection of static lambda: {older.stderr}"
        )

    states = tuple(product((False, True), repeat=2))
    releases = {
        state: build(root / f"release-{i}", cc, f"-std={standard}", backend, state)
        for i, state in enumerate(states)
    }
    with TABLE.open() as source:
        canonical = [
            ((bool(old), False), (bool(new), False), client)
            for old, new, client in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, states, range(len(CLIENTS))))
    selected = canonical if reduced else reference

    def observe(row: tuple[State, State, int]) -> tuple[bool, bool, bool, bool]:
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
    for static in (False, True):
        _check(
            backend,
            releases[static, False][0],
            releases[static, True][0],
            static,
            static,
        )
        _check(
            backend,
            releases[static, True][0],
            releases[static, False][0],
            static,
            static,
        )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": HEADS,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "compact_rows": projected,
        "const_object_control": [releases[state][1][-1] for state in states],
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
