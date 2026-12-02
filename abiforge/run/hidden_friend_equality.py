"""Replay hidden equality deletion, ADL, and qualified lookup with real compilers."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import judged
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.hidden_friend_equality import (
    CLIENTS,
    HEAD,
    SYMBOL,
    VARIANTS,
    Outcome,
    Row,
    State,
    Variant,
    expected,
    header,
)
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/hidden_friend_equality.csv"
)
ERRORS = {
    Outcome.DELETED: ("deleted",),
    Outcome.ABSENT: (
        "not declared",
        "undeclared",
        "not defined",
        "no match",
        "invalid operands",
    ),
    Outcome.QUALIFIED_UNAVAILABLE: ("not a member of", "no member named"),
}


def build(
    root: Path, cc: str, flag: str, backend: str, variant: Variant
) -> tuple[AbiSnapshot, tuple[Outcome, ...]]:
    state, private = variant
    root.mkdir()
    api, library = root / "api.hpp", root / "libprobe.so"
    api.write_text(header(state, private))
    invoke = [cc, flag, "-pedantic-errors"]
    run(
        [*invoke, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", library],
        root,
        '#include "api.hpp"\nint anchor() { return 42; }\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != {"anchor"}:
        raise ValueError(f"{variant}: expected only the stable export")

    observed = []
    for client, source in enumerate(CLIENTS):
        result = run(
            [*invoke, "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n' + source + "\n",
            check=False,
        )
        want = expected(state, client)
        valid = (
            result.returncode == 0
            if want is Outcome.ACCEPTED
            else result.returncode == 1
            and any(
                "error:" in line and any(word in line for word in ERRORS[want])
                for line in result.stderr.splitlines()
            )
        )
        if not valid:
            raise ValueError(
                f"{variant} client {client}: expected {want}: {result.stderr}"
            )
        observed.append(want)

    snapshot = inspect(library, api, backend, [flag])
    friend = snapshot.function_map.get(SYMBOL)
    if (state is State.ABSENT) != (friend is None) or (
        friend is not None
        and (
            friend.is_deleted != (state is State.DELETED)
            or friend.is_hidden_friend is not True
            or friend.hidden_friend_owner != "api::P"
        )
    ):
        raise ValueError(f"{backend} {variant}: wrong exact hidden-friend state")
    return snapshot, tuple(observed)


def _check(
    backend: str, old: AbiSnapshot, new: AbiSnapshot, before: State, after: State
) -> None:
    verdict, _, _, findings = judged(old, new)
    exact = sorted(f.kind for f in findings if f.symbol == SYMBOL)
    want = {
        (State.CALLABLE, State.DELETED): {"FUNC_DELETED"},
        (State.CALLABLE, State.ABSENT): {
            "INLINE_FUNCTION_REMOVED",
            "HIDDEN_FRIEND_REMOVED",
        },
        (State.ABSENT, State.CALLABLE): {"FUNC_ADDED", "HIDDEN_FRIEND_ADDED"},
    }.get((before, after), set())
    loss = "BREAKING" if backend == "clang" and after is State.DELETED else "API_BREAK"
    expected_verdict = (
        loss if before is State.CALLABLE and after is not before else None
    )
    if before is after:
        expected_verdict = "NO_CHANGE"
    if exact != sorted(want) or (
        expected_verdict is not None and verdict != expected_verdict
    ):
        raise ValueError(
            f"{backend} {before.name} -> {after.name}: {verdict} {exact}; expected {expected_verdict} {want}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    releases = {
        variant: build(
            root / f"release-{index}", cc, f"-std={standard}", backend, variant
        )
        for index, variant in enumerate(VARIANTS)
    }
    with TABLE.open() as source:
        canonical: list[Row] = [
            ((State(a), False), (State(b), False), role)
            for a, b, role in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(VARIANTS, VARIANTS, range(len(CLIENTS))))
    selected = canonical if reduced else reference

    def observe(row: Row) -> tuple[State, State, Outcome, Outcome]:
        old, new, role = row
        return old[0], new[0], releases[old][1][role], releases[new][1][role]

    projected = [observe(row) for row in canonical]
    if set(projected) != {observe(row) for row in reference} or len(
        set(projected)
    ) != len(projected):
        raise ValueError("compiler outcomes differ from the Lean projection")

    pairs = sorted({(old, new) for old, new, _ in selected})
    for old, new in pairs:
        _check(backend, releases[old][0], releases[new][0], old[0], new[0])
    for state in State:
        public, private = releases[state, False][0], releases[state, True][0]
        _check(backend, public, private, state, state)
        _check(backend, private, public, state, state)
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_heads": [HEAD],
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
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
