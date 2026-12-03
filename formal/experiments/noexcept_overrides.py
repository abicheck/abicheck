"""Replay virtual exception specifications with a fixed consumer and provider ABI."""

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
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.noexcept_overrides import (
    DIRECT_CLIENT,
    OVERRIDE_CLIENT,
    STATES,
    SYMBOL,
    Finality,
    State,
    header,
    provider,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

EDITIONS = ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26")
TABLE = Path(__file__).resolve().parents[1] / "fixtures/noexcept_overrides.csv"
Row = tuple[Finality, State, State]


def build(
    root: Path,
    state: State,
    finality: Finality,
    cc: str,
    backend: str,
    standard: str,
    *,
    contents: str | None = None,
) -> tuple[Path, bool]:
    root.mkdir()
    api, library = root / "api.hpp", root / "libapi.so"
    api.write_text(
        header(finality, state) if contents is None else contents, encoding="utf-8"
    )
    source = '#include "api.hpp"\n'
    driver = [cc, f"-std={standard}", "-pedantic-errors", "-x", "c++"]
    run(
        [*driver, "-shared", "-fPIC", "-", "-o", library],
        root,
        source + provider(state),
    )
    exports = {
        line.split()[-1]
        for line in run(
            ["nm", "-D", "--defined-only", library], root
        ).stdout.splitlines()
    }
    if SYMBOL not in exports:
        raise ValueError(f"{root}: virtual method was not exported")
    syntax_only = [*driver, "-fsyntax-only", "-"]
    fact = str(state[0]).lower()
    run(
        syntax_only,
        root,
        f'{source}{DIRECT_CLIENT}static_assert(noexcept(api::Entry().value()) == {fact}, "exception specification");\n',
    )
    result = run(syntax_only, root, source + OVERRIDE_CLIENT, check=False)
    if result.returncode not in (0, 1) or (
        result.returncode == 1
        and not any(
            "error:" in line and ("final" in line or "exception spec" in line)
            for line in result.stderr.splitlines()
        )
    ):
        raise ValueError((root, result.returncode, result.stderr))
    accepts_override = result.returncode == 0
    if accepts_override != (finality is Finality.OPEN and not state[0]):
        raise ValueError((root, state, finality, result.stderr))

    evidence = snapshot(
        library,
        [api],
        version=root.name,
        is_cxx=True,
        backend=backend,
        gcc_options=f"-std={standard}",
    )
    if evidence.ast_producer != backend:
        raise ValueError((root, evidence.ast_producer, backend))
    path = root / "snapshot.json"
    save_snapshot(evidence, path)
    return path, accepts_override


def compare(
    old: tuple[Path, bool], new: tuple[Path, bool], before: State, after: State
) -> dict[str, object]:
    changes = []
    verdict = "NO_CHANGE"
    if not before[0] and after[0]:
        verdict = "COMPATIBLE"
        changes.append(("func_noexcept_added", SYMBOL))
        if old[1] and not new[1]:
            verdict = "API_BREAK"
            changes.append(("func_virtual_noexcept_added", SYMBOL))
    elif before[0] and not after[0]:
        verdict = "COMPATIBLE_WITH_RISK"
        changes.append(("func_noexcept_removed", SYMBOL))
    result = run_compare_request(
        CompareRequest(InputSpec(path=old[0]), InputSpec(path=new[0]), depth="headers")
    ).diff
    kinds = sorted((change.kind.value, change.symbol) for change in result.changes)
    if kinds != changes or result.verdict.name != verdict:
        raise ValueError((old, new, (verdict, changes), (result.verdict.name, kinds)))
    return {"verdict": result.verdict.name, "findings": kinds}


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    reference = [
        (mode, before, after)
        for mode in Finality
        for before, after in product(STATES, repeat=2)
    ]
    modes = tuple(Finality)
    specs = {"0": False, "1": True}
    compact: list[Row]
    with TABLE.open(newline="", encoding="utf-8") as table:
        compact = [
            (modes[int(mode)], (specs[before], False), (specs[after], False))
            for mode, before, after in csv.reader(table)
        ]
    if set(compact) != {(mode, a, b) for mode, a, b in reference if not (a[1] or b[1])}:
        raise ValueError(
            "The Lean schedule is missing a finality or exception-specification pair"
        )
    selected = compact if reduced else reference
    states_to_build = {(mode, state) for mode, a, b in selected for state in (a, b)}
    releases = {
        (finality, state): build(
            root / f"{finality}-{STATES.index(state)}",
            state,
            finality,
            cc,
            backend,
            standard,
        )
        for finality, state in sorted(states_to_build)
    }

    def observe(
        mode: Finality, a: State, b: State
    ) -> tuple[Finality, bool, bool, bool, bool]:
        return mode, a[0], b[0], releases[mode, a][1], releases[mode, b][1]

    observations = {observe(*row) for row in selected}
    if (
        len(compact) != len(observations)
        or {observe(*row) for row in compact} != observations
    ):
        raise ValueError("The Lean schedule did not cover the compiler observations")
    return {
        "edition": edition,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "rows": [
            dict(
                mode=mode,
                before=a,
                after=b,
                throwing_override_accepted=observe(mode, a, b)[-2:],
                **compare(releases[mode, a], releases[mode, b], a, b),
            )
            for mode, a, b in selected
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-noexcept-overrides-") as work:
        result = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
