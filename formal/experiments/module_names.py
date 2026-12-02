"""Replay module naming and the original importer's ELF initializer needs."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.module_names import (
    NAMES,
    STATES,
    State,
    importer,
    initializer,
    interface,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .compiled_module import capture_interface, compile_interface

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_names.csv"
EDITIONS = ("c++20", "c++23", "c++26")
Observation = tuple[int, bool]


def build(
    root: Path, state: State, standard: str, compiler: str
) -> tuple[Path, Observation]:
    root.mkdir()
    source, library = root / "api.cppm", root / "libprobe.so"
    index, active, _ = state
    name = NAMES[index]
    symbol = initializer(name)
    source.write_text(interface(state))
    flags = compile_interface(root, source, name, standard, compiler)
    run([compiler, "-shared", "-s", "provider.o", "-o", library], root)
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != {"entry", symbol}:
        raise ValueError((root, "unexpected exports", exports))
    client = [compiler, *flags, "-pedantic-errors", "-x", "c++"]
    run([*client, "-c", "-", "-o", "client.o"], root, importer(name))
    for other in NAMES:
        if other != name:
            result = run(
                [*client, "-fsyntax-only", "-"], root, importer(other), check=False
            )
            if result.returncode != 1 or other not in result.stderr:
                raise ValueError(
                    (root, "unexpected importer outcome", other, result.stderr)
                )
    undefined = run(["nm", "-u", "client.o"], root).stdout
    imports = {line.split()[-1] for line in undefined.splitlines()}
    if imports != ({"entry", symbol} if active else {"entry"}):
        raise ValueError((root, "unexpected client dependencies", imports))
    run([compiler, "client.o", library, "-o", "client"], root)
    run([root / "client"], root)
    return capture_interface(root, source, library, standard), (
        index,
        symbol in imports,
    )


def link_frozen(
    old: Path, new: Path, before: Observation, after: Observation, compiler: str
) -> bool:
    directory = old.parent
    result = run(
        [compiler, "client.o", new.parent / "libprobe.so", "-o", "frozen"],
        directory,
        check=False,
    )
    renamed = before[0] != after[0]
    expected = 1 if renamed and before[1] else 0
    name = NAMES[before[0]]
    if result.returncode != expected or (
        expected
        and name not in result.stderr
        and initializer(name) not in result.stderr
    ):
        raise ValueError(
            (
                old.parent.name,
                new.parent.name,
                "unexpected frozen link",
                result.returncode,
                result.stderr,
            )
        )
    if result.returncode == 0:
        run([directory / "frozen"], directory)
    return result.returncode == 0


def check_pair(
    old: Path, new: Path, before: Observation, after: Observation
) -> dict[str, object]:
    result = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    old_name, new_name = NAMES[before[0]], NAMES[after[0]]
    old_symbol, new_symbol = initializer(old_name), initializer(new_name)
    renamed = old_name != new_name
    expected = (
        [
            (
                "func_removed",
                "entry",
                old_name,
                new_name,
                "declaration_removed_export_kept",
            ),
            ("func_removed_elf_only", old_symbol, old_symbol, None, None),
            ("func_added_elf_only", new_symbol, None, new_symbol, None),
        ]
        if renamed
        else [("exported_not_public", old_symbol, None, old_symbol, None)]
    )
    expected.extend(
        ("public_not_exported", symbol, symbol, None, None)
        for symbol in ("_ZL4seed", "_ZL5state")
    )
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value, c.modulation_reason)
        for c in result.changes
    )
    verdict = "BREAKING" if renamed else "NO_CHANGE"
    if (result.verdict.name, findings) != (verdict, sorted(expected)):
        raise ValueError(
            (
                old.parent.name,
                new.parent.name,
                (verdict, expected),
                (result.verdict.name, findings),
            )
        )
    return dict(verdict=verdict, findings=findings)


def replay(root: Path, edition: str, compiler: str, *, reduced: bool) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots, observations = {}, {}
    for state in STATES:
        path, observed = build(
            root / "-".join(str(int(x)) for x in state), state, standard, compiler
        )
        snapshots[state], observations[state] = path, observed
    canonical = {observations[state]: state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((a, bool(b)), (c, bool(d)))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(observations[a], observations[b]) for a, b in reference}:
        raise ValueError(
            "Lean schedule differs from the ordered module name and initializer observations"
        )
    frozen_links = {
        (a, b): link_frozen(
            snapshots[canonical[a]], snapshots[canonical[b]], a, b, compiler
        )
        for a, b in schedule
    }
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        before, after = observations[a], observations[b]
        return dict(
            old=a,
            new=b,
            original_object_links=frozen_links[before, after],
            **check_pair(snapshots[a], snapshots[b], before, after),
        )

    return dict(
        edition=edition,
        compiler=compiler,
        backend="clang-headers",
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        executed_link_controls=len(frozen_links),
        observations=[(state, observations[state]) for state in STATES],
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[observations[state]], state)
            for state in STATES
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-module-names-") as work:
        receipt = replay(Path(work), args.std, args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
