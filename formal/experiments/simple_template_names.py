"""Replay deduction guides and compare resolved return types in saved snapshots."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Callable, Sequence
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model import template_argument_names
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.simple_template_names import (
    FACTORIES,
    STATES,
    SYMBOLS,
    TYPES,
    State,
    header,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
ReturnTypes = tuple[int, int]


def build(
    root: Path,
    state: State,
    cc: str,
    flag: str,
    backend: str,
    *,
    make_header: Callable[[State], str] = header,
    types: Sequence[str] = TYPES,
) -> tuple[Path, ReturnTypes]:
    root.mkdir()
    api, library = root / "api.hpp", root / "libboxes.so"
    api.write_text(make_header(state), encoding="utf-8")
    flags = [cc, flag, "-pedantic-errors", "-x", "c++"]
    run(
        [*flags, "-shared", "-fPIC", "-fvisibility-inlines-hidden", "-", "-o", library],
        root,
        '#include "api.hpp"\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != set(SYMBOLS):
        raise ValueError((root, exports))
    observed = []
    for factory, expected in zip(FACTORIES, state[:2], strict=True):
        accepted = []
        for index, typ in enumerate(types):
            result = run(
                [*flags, "-fsyntax-only", "-"],
                root,
                f'#include "api.hpp"\nstatic_assert(__is_same(decltype({factory}()), {typ}));',
                check=False,
            )
            if result.returncode == 0:
                accepted.append(index)
            elif (
                result.returncode != 1 or "static assertion failed" not in result.stderr
            ):
                raise ValueError((state, factory, result.stderr))
        if accepted != [expected]:
            raise ValueError((state, factory, accepted))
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


def compare(
    old: tuple[Path, ReturnTypes],
    new: tuple[Path, ReturnTypes],
    *,
    types: Sequence[str] = TYPES,
    with_deduction_guides: bool = True,
) -> dict[str, object]:
    expected = [
        (kind, symbol, types[before], types[after])
        for symbol, before, after in zip(SYMBOLS, old[1], new[1], strict=True)
        if before != after
        for kind in ("func_return_changed", "template_return_type_changed")
    ]
    if expected and with_deduction_guides:

        def guides(returns: ReturnTypes) -> str:
            first, second = returns
            return f"Box: auto (char) -> {types[second]}; Box: auto (int) -> {types[first]}"

        expected.append(
            ("deduction_guide_set_changed", "Box", guides(old[1]), guides(new[1]))
        )
    expected.sort()
    verdict = "BREAKING" if expected else "NO_CHANGE"
    diff = run_compare_request(
        CompareRequest(InputSpec(path=old[0]), InputSpec(path=new[0]), depth="headers")
    ).diff
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
    )
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, verdict, expected, diff.verdict.name, findings))
    return dict(verdict=verdict, findings=findings)


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool,
    template_arguments: bool = False,
) -> dict[str, object]:
    cc = resolve_driver(cc)
    std = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if std is None:
        raise ValueError(f"{cc} cannot select C++26")
    make_header, names = (
        (template_argument_names.header, template_argument_names.TYPES)
        if template_arguments
        else (header, TYPES)
    )
    releases = {
        state: build(
            root / f"release-{i}",
            state,
            cc,
            f"-std={std}",
            backend,
            make_header=make_header,
            types=names,
        )
        for i, state in enumerate(STATES)
    }
    canonical = {
        types: state for state, (_, types) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[a, b], canonical[c, d])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    observations = {(releases[a][1], releases[b][1]) for a, b in reference}
    if {(releases[a][1], releases[b][1]) for a, b in compact} != observations or len(
        compact
    ) != len(observations):
        raise ValueError("Lean schedule differs from the ordered compiler returns")
    selection = compact if reduced else reference

    def row(a: State, b: State) -> dict[str, object]:
        return dict(
            old=a,
            new=b,
            **compare(
                releases[a],
                releases[b],
                types=names,
                with_deduction_guides=not template_arguments,
            ),
        )

    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, result) for state, (_, result) in releases.items()],
        rows=[row(a, b) for a, b in selection],
        spelling_controls=[
            row(canonical[result], state)
            for state, (_, result) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--template-arguments", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-template-names-") as work:
        receipt = replay(
            Path(work),
            args.cc,
            args.backend,
            reduced=args.reduced,
            template_arguments=args.template_arguments,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
