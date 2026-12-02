"""Replay type changes behind stable namespace-scope enumerator names."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.using_enum import MEMBERS, RECORD_CLIENTS, TARGETS, retarget_header
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver
from abiforge.run.using_enum import EDITIONS, build_release

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/using_enum_retarget.csv"


def _derived(body: str) -> str:
    return f"struct Client : api::Port {{\n{body}}};\n"


def build(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    target: int,
    spelling: int,
    *,
    mixed: bool = False,
    access: str | None = None,
) -> tuple[AbiSnapshot, dict[str, int]]:
    scope = "api" if access is None else "api::Port"
    # These untyped clients continue to see exactly the same numeric values.
    checks = "".join(
        f"static_assert(static_cast<int>({scope}::{name}) == {value});\n"
        for name, value in MEMBERS.items()
    )
    if access is not None:
        checks = _derived(checks) + "static_assert(sizeof(api::Port) == sizeof(int));\n"
    checks += "".join(
        f"static_assert(static_cast<int>(api::{owner}::ready) == {MEMBERS['ready']});\n"
        for owner in TARGETS
    )
    checks += "static_assert(static_cast<int>(control::ready) == 42);\n"
    api, library = build_release(
        root,
        cc,
        flag,
        retarget_header(target, spelling, mixed=mixed, access=access),
        checks,
    )
    owners = {}
    for name, client in product(
        MEMBERS, RECORD_CLIENTS if access is not None else ("external",)
    ):
        inaccessible = client == "external" and access == "protected"
        accepted = []
        for candidate, owner in enumerate(TARGETS):
            assertion = f'static_assert(__is_same(decltype({scope}::{name}), api::{owner}), "enum target contract");\n'
            source = '#include "api.hpp"\n' + (
                _derived(assertion) if client == "derived" else assertion
            )
            result = run(
                [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
                root,
                source,
                check=False,
            )
            if result.returncode == 0:
                accepted.append(candidate)
                continue
            expected_diagnostic = (
                "protected" in result.stderr
                if inaccessible
                else any(
                    "error: static assertion failed" in line
                    and "enum target contract" in line
                    for line in result.stderr.splitlines()
                )
            )
            if result.returncode != 1 or not expected_diagnostic:
                raise ValueError(
                    f"{client} {name}: unexpected diagnostic: {result.stderr}"
                )
        expected = int(name == "busy") if mixed else target
        if accepted != ([] if inaccessible else [expected]):
            raise ValueError(
                f"{client} {name} resolves to {accepted}, expected "
                f"{'inaccessible' if inaccessible else TARGETS[expected]}"
            )
        if accepted:
            owners[name] = accepted[0]
    return inspect(library, api, backend, [flag]), owners


def _check(before: AbiSnapshot, after: AbiSnapshot, expected: set[str]) -> None:
    expected_verdict = "API_BREAK" if expected else "NO_CHANGE"
    actual = answer(before, after)
    if (
        set(actual["findings"])
        != {("CONSTANT_CHANGED", f"api::{name}") for name in expected}
        or actual["verdict"] != expected_verdict
    ):
        raise ValueError(f"expected {expected_verdict} on {expected}, got {actual}")


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    flag = f"-std={standard}"
    states = tuple(product(range(len(TARGETS)), range(2)))
    releases = {
        (owner, spelling): build(
            root / f"{owner}-{spelling}", cc, flag, backend, owner, spelling
        )
        for owner, spelling in states
    }
    names = tuple(MEMBERS)
    with TABLE.open() as source:
        keys = [
            (names[name], old, new)
            for name, old, new in (map(int, row) for row in csv.reader(source))
        ]
    canonical = [(name, (old, 0), (new, 0)) for name, old, new in keys]
    reference = tuple(product(names, states, states))
    selected = canonical if reduced else reference

    for old, new in sorted({(old, new) for _, old, new in selected}):
        before, prior = releases[old]
        after, current = releases[new]
        _check(before, after, {name for name in names if prior[name] != current[name]})

    def observe(
        row: tuple[str, tuple[int, int], tuple[int, int]],
    ) -> tuple[str, int, int]:
        name, old, new = row
        return name, releases[old][1][name], releases[new][1][name]

    required = set(product(names, range(len(TARGETS)), range(len(TARGETS))))
    compact_rows = [observe(row) for row in canonical]
    if len(compact_rows) != len(required) or set(compact_rows) != required:
        raise ValueError("the compact schedule differs from the Lean projection")
    if {observe(row) for row in selected} != required:
        raise ValueError("the replay did not cover every projected type pair")

    first = releases[0, 0][0]
    mixed, _ = build(root / "mixed", cc, flag, backend, 0, 0, mixed=True)
    _check(first, mixed, {"busy"})
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "standard_flag": flag,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "compact_rows": compact_rows,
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
