"""Replay preprocessing operators against saved public-contract comparisons."""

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
from abiforge.model.preprocessing_operator import (
    BASE,
    DECLARATION_CLIENT,
    LINK_CLIENT,
    STATES,
    STRINGIZED_CLIENT,
    SYMBOL,
    Declaration,
    State,
    header,
    provider,
    semantics,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/preprocessing_operator.csv"
EDITIONS = ("c++20", "c++23", "c++26")
Observation = tuple[bool, str, bool | None, bool]


def build(
    root: Path, state: State, standard: str, compiler: str, backend: str
) -> tuple[Path, Observation]:
    root.mkdir()
    api, source, lib = (
        root / name for name in ("api.hpp", "provider.cpp", "libprobe.so")
    )
    api.write_text(header(state))
    source.write_text(provider(state))
    flag = f"-std={standard}"
    build_args = [compiler, flag, "-pedantic-errors"]
    run([*build_args, "-fPIC", "-shared", "-s", source, "-o", lib], root)
    exports = run(["nm", "-D", "--defined-only", lib], root).stdout
    names = {line.split()[-1] for line in exports.splitlines()}
    declaration, exported, _ = state
    if names != ({BASE, SYMBOL} if exported else {BASE}):
        raise ValueError((state, "unexpected ELF export set", names))

    syntax = [*build_args, "-fsyntax-only", "-x", "c++", "-"]
    run(syntax, root, STRINGIZED_CLIENT)
    for flags, expected in (
        ([], False),
        (["-DFEATURE"], declaration != Declaration.ABSENT),
    ):
        use = run([*syntax, *flags], root, DECLARATION_CLIENT, check=False)
        if use.returncode != (0 if expected else 1) or (
            not expected and SYMBOL not in use.stderr
        ):
            raise ValueError(
                (state, flags, "unexpected declaration lookup", use.stderr)
            )

    run([*build_args, "-x", "c++", "-c", "-", "-o", "client.o"], root, LINK_CLIENT)
    link = run([compiler, "client.o", lib, "-o", "client"], root, check=False)
    if link.returncode != (0 if exported else 1) or (
        not exported and SYMBOL not in link.stderr
    ):
        raise ValueError((state, "unexpected frozen-client link", link.stderr))
    if exported:
        run([root / "client"], root)

    snap = snapshot(
        lib, [api], version="1", is_cxx=True, backend=backend, gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != backend:
        raise ValueError((state, f"{backend} header evidence unavailable"))
    if SYMBOL in (func.mangled for func in snap.declarations.functions):
        raise ValueError((state, "expected the additional name to be inactive"))
    fact = snap.public_header_identifiers_fact
    if fact is None:
        raise ValueError((state, "missing identifier index fact"))
    member = None if fact.value is None else SYMBOL in fact.value
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path, (
        declaration is not Declaration.ABSENT,
        fact.status.value,
        member,
        SYMBOL in names,
    )


def check_pair(
    snapshots: dict[State, Path], old: State, new: State
) -> dict[str, object]:
    result = run_compare_request(
        CompareRequest(
            InputSpec(path=snapshots[old]),
            InputSpec(path=snapshots[new]),
            depth="headers",
            contract="public",
        )
    ).diff
    expected = []
    verdict = "NO_CHANGE"
    if old[1] != new[1]:
        judged = old if old[1] else new
        kind = "func_removed_elf_only" if old[1] else "func_added_elf_only"
        relevance = (
            "UNKNOWN_UNPROVEN"
            if judged[0] is Declaration.ABSENT
            else "UNKNOWN_UNRESOLVED"
        )
        expected.append((kind, SYMBOL, relevance))
        if new[1]:
            verdict = "COMPATIBLE_WITH_RISK"
            # an undeclared export is also one the contract cannot place
            expected += [
                ("undocumented_export_ratio_increased", "<surface>", "NOT_APPLICABLE"),
                ("unresolved_export_ratio_increased", "<surface>", "NOT_APPLICABLE"),
            ]
    elif new[1]:
        expected.append(("exported_not_public", SYMBOL, "NOT_APPLICABLE"))
    rows = [(c.kind.value, c.symbol, c.contract_relevance) for c in result.changes]
    if result.verdict.name != verdict or rows != expected:
        raise ValueError((old, new, (verdict, expected), (result.verdict.name, rows)))
    reasons = [c.contract_reason_code for c in result.changes]
    return dict(
        old=old, new=new, verdict=result.verdict.name, findings=rows, reasons=reasons
    )


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots = {}
    observations: dict[State, Observation] = {}
    for state in STATES:
        path, observed = build(
            root / "-".join(str(int(x)) for x in state),
            state,
            standard,
            compiler,
            backend,
        )
        declaration = state[0]
        expected_index = (
            ("unsupported", None)
            if declaration is Declaration.PASTED
            else ("present", declaration is Declaration.WRITTEN)
        )
        if observed[1:3] != expected_index:
            raise ValueError((state, "unexpected identifier index", observed))
        snapshots[state] = path
        observations[state] = observed
    canonical = {semantics(state): state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            (canonical[a], canonical[b])
            for a, b in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if {(observations[a], observations[b]) for a, b in schedule} != {
        (observations[a], observations[b]) for a, b in reference
    }:
        raise ValueError("Lean schedule differs from measured release observations")
    selected = schedule if reduced else reference
    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        states=[dict(state=state, observation=observations[state]) for state in STATES],
        rows=[check_pair(snapshots, a, b) for a, b in selected],
        spelling_controls=[
            check_pair(snapshots, canonical[semantics(state)], state)
            for state in STATES
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-preprocessing-operator-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
