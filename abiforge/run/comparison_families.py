"""Replay independent ordering and equality losses against frozen C++ clients."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.comparison_families import (
    CLIENTS,
    HIDDEN_FRIEND_CLIENTS,
    HIDDEN_FRIEND_SYMBOLS,
    MEMBER_SYMBOLS,
    SUBOBJECT_SYMBOLS,
    VARIANTS,
    Release,
    Row,
    Variant,
    header,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/comparison_families.csv"
Acceptance = dict[tuple[bool, bool], bool]


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: Release,
    *,
    explicit_equality: bool = False,
    manual_ordering: bool = False,
    hidden_friends: bool = False,
) -> tuple[AbiSnapshot, Acceptance]:
    root.mkdir()
    api, library = root / "api.hpp", root / "libprobe.so"
    api.write_text(
        header(
            state,
            explicit_equality=explicit_equality,
            manual_ordering=manual_ordering,
            hidden_friends=hidden_friends,
        )
    )
    invoke = [cc, flag, "-pedantic-errors"]
    run(
        [*invoke, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", library],
        root,
        '#include "api.hpp"\nint anchor() { return 42; }\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != {"anchor"}:
        raise ValueError(f"{state}: expected only the stable export")

    equality_declared = explicit_equality or not manual_ordering
    observed = {}
    clients = HIDDEN_FRIEND_CLIENTS if hidden_friends else CLIENTS
    for client, expression in clients.items():
        result = run(
            [*invoke, "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n'
            f"bool use(const api::P& a, const api::P& b) {{ return {expression}; }}\n",
            check=False,
        )
        observed[client] = result.returncode == 0
        expected = state[client[0]]
        diagnostics = ("deleted",)
        if client[0] and not equality_declared:
            expected = False
            diagnostics = (
                "no member named",
                "no match",
                "invalid operands",
                "not declared",
                "undeclared",
                "not defined",
            )
        if observed[client] != expected or (
            result.returncode
            and (
                result.returncode != 1
                or not any(
                    "error:" in line and any(message in line for message in diagnostics)
                    for line in result.stderr.splitlines()
                )
            )
        ):
            raise ValueError(
                f"{state} {client}: unexpected compiler result: {result.stderr}"
            )

    snapshot = inspect(library, api, backend, [flag])
    symbols = HIDDEN_FRIEND_SYMBOLS if hidden_friends else MEMBER_SYMBOLS
    ordering, equality = (snapshot.function_map.get(symbol) for symbol in symbols)
    if ordering is None or ordering.is_deleted == state[0]:
        raise ValueError(f"{state} {backend}: missing exact ordering declaration state")
    if equality_declared != (equality is not None) or (
        equality is not None
        and (
            equality.is_compiler_generated != (not explicit_equality)
            or equality.is_deleted == state[1]
        )
    ):
        raise ValueError(f"{state} {backend}: missing exact equality declaration state")
    if hidden_friends and any(
        fn.is_hidden_friend is not True or fn.hidden_friend_owner != "api::P"
        for fn in (ordering, equality)
        if fn is not None
    ):
        raise ValueError(f"{state} {backend}: wrong hidden-friend owner")
    return snapshot, observed


def _check(
    backend: str,
    old: AbiSnapshot,
    new: AbiSnapshot,
    before: Release,
    after: Release,
    symbols: tuple[str, str],
) -> None:
    expected = {
        ("FUNC_DELETED", symbol)
        for index in (0, 1)
        if before[index] and not after[index]
        for symbol in (symbols[index], SUBOBJECT_SYMBOLS[index])
    }
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    targets = frozenset((*symbols, *SUBOBJECT_SYMBOLS))
    exact = [(f.kind, f.symbol) for f in findings if f.symbol in targets]
    expected_verdict = "API_BREAK" if expected else "NO_CHANGE"
    if verdict != expected_verdict or sorted(exact) != sorted(expected):
        raise ValueError(
            f"{backend} {before} -> {after}: {verdict} {exact}; expected {expected_verdict} {expected}"
        )


def replay(
    root: Path,
    cc: str,
    backend: str,
    edition: str,
    *,
    reduced: bool = False,
    hidden_friends: bool = False,
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    releases = {
        (state, declared): build(
            root / f"release-{index}",
            cc,
            flag,
            backend,
            state,
            explicit_equality=declared,
            hidden_friends=hidden_friends,
        )
        for index, (state, declared) in enumerate(VARIANTS)
    }
    with TABLE.open() as source:
        canonical: list[Row] = [
            (((a, b), declared_old), ((c, d), declared_new), family, False)
            for a, b, declared_old, c, d, declared_new, family in (
                map(lambda bit: bool(int(bit)), row) for row in csv.reader(source)
            )
        ]
    reference = [
        (old, new, family, rewritten)
        for old, new, (family, rewritten) in product(VARIANTS, VARIANTS, CLIENTS)
    ]
    selected = canonical if reduced else reference

    def observe(row: Row) -> tuple[Variant, Variant, bool, bool, bool]:
        old, new, family, rewritten = row
        client = (family, rewritten)
        return old, new, family, releases[old][1][client], releases[new][1][client]

    projected = [observe(row) for row in canonical]
    if set(projected) != {observe(row) for row in reference} or len(
        set(projected)
    ) != len(projected):
        raise ValueError("compiler observations differ from the Lean projection")
    pairs = sorted({(old, new) for old, new, _, _ in selected})
    symbols = HIDDEN_FRIEND_SYMBOLS if hidden_friends else MEMBER_SYMBOLS
    for old, new in pairs:
        _check(backend, releases[old][0], releases[new][0], old[0], new[0], symbols)
    available = (True, True)
    explicit, _ = build(
        root / "manual-with-equality",
        cc,
        flag,
        backend,
        available,
        explicit_equality=True,
        manual_ordering=True,
        hidden_friends=hidden_friends,
    )
    absent, _ = build(
        root / "manual-without-equality",
        cc,
        flag,
        backend,
        available,
        manual_ordering=True,
        hidden_friends=hidden_friends,
    )
    judgement = CHECKER.judge(explicit, absent)
    verdict, findings = judgement.verdict, judgement.findings
    exact = [
        (f.kind, f.symbol)
        for f in findings
        if f.symbol in (*symbols, *SUBOBJECT_SYMBOLS)
    ]
    expected_removals = [("INLINE_FUNCTION_REMOVED", symbols[1])]
    if hidden_friends:
        expected_removals.append(("HIDDEN_FRIEND_REMOVED", symbols[1]))
    if verdict != "API_BREAK" or sorted(exact) != sorted(expected_removals):
        raise ValueError(
            f"{backend}: removing only equality returned {verdict} {exact}"
        )
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "hidden_friends": hidden_friends,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "checker_release_pairs": len(pairs),
        "absence_control": exact,
        "compact_rows": projected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--hidden-friends", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            args.std,
            reduced=args.reduced,
            hidden_friends=args.hidden_friends,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
