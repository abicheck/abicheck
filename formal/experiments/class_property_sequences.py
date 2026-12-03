"""Replay class property sequences with compiler derivation probes."""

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
from abiforge.model.class_property_sequences import (
    CLASSES,
    INVALID,
    STATES,
    State,
    class_client,
    header,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
Finality = tuple[bool, bool]


def build(
    root: Path, state: State, cc: str, backend: str, flag: str
) -> tuple[Path, Finality]:
    api, library = build_release(root, cc, flag, header(state))
    observed = []
    for name, sealed in zip(CLASSES, state[:2], strict=True):
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            '#include "api.hpp"\n' + class_client(name),
            check=False,
        )
        if result.returncode != int(sealed) or (
            sealed
            and not any(
                "error:" in line and "final" in line
                for line in result.stderr.splitlines()
            )
        ):
            raise ValueError((state, name, result.stderr))
        observed.append(result.returncode == 1)
    first, second = observed
    snap = snapshot(
        library,
        [api],
        version=root.name,
        is_cxx=True,
        backend=backend,
        gcc_options=flag,
    )
    recorded = {
        record.name: record.is_final_fact.value
        for record in snap.declarations.types
        if record.name in CLASSES
    }
    if recorded != dict(zip(CLASSES, observed, strict=True)):
        raise ValueError((state, backend, recorded, observed))
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path, (first, second)


def compare(
    old: tuple[Path, Finality], new: tuple[Path, Finality]
) -> dict[str, object]:
    expected = sorted(
        ("type_became_final" if after else "type_lost_final", name)
        for name, before, after in zip(CLASSES, old[1], new[1], strict=True)
        if before != after
    )
    verdict = "NO_CHANGE"
    if expected:
        verdict = (
            "API_BREAK"
            if any(kind == "type_became_final" for kind, _ in expected)
            else "COMPATIBLE_WITH_RISK"
        )
    result = run_compare_request(
        CompareRequest(InputSpec(path=old[0]), InputSpec(path=new[0]), depth="headers")
    ).diff
    findings = sorted((change.kind.value, change.symbol) for change in result.changes)
    if (result.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, verdict, expected, result.verdict.name, findings))
    return dict(verdict=verdict, findings=findings)


def replay(root: Path, cc: str, backend: str, *, reduced: bool) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    flag = f"-std={standard}"
    for declaration in INVALID:
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            header((False, False, 0)) + declaration,
            check=False,
        )
        if result.returncode != 1 or "error:" not in result.stderr:
            raise ValueError((cc, declaration, result.stderr))
    releases = {
        state: build(root / f"release-{index}", state, cc, backend, flag)
        for index, state in enumerate(STATES)
    }
    canonical = {
        finality: state for state, (_, finality) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[bool(a), bool(b)], canonical[bool(c), bool(d)])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    observed = {(releases[a][1], releases[b][1]) for a, b in reference}
    if {(releases[a][1], releases[b][1]) for a, b in compact} != observed or len(
        compact
    ) != len(observed):
        raise ValueError("Lean schedule differs from the observed finality pairs")

    def row(old: State, new: State) -> dict[str, object]:
        return dict(old=old, new=new, **compare(releases[old], releases[new]))

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, finality) for state, (_, finality) in releases.items()],
        rows=[row(old, new) for old, new in selection],
        spelling_controls=[
            row(canonical[finality], state)
            for state, (_, finality) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-class-properties-") as work:
        receipt = replay(Path(work), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
