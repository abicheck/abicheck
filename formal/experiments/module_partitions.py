"""Replay partition retargets against sibling TUs and a frozen public importer."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.module_names import initializer
from abiforge.model.module_partitions import (
    FACADE,
    FUNCTIONS,
    LEAVES,
    PUBLIC_CLIENT,
    STATES,
    STEMS,
    State,
    interface,
    partition,
    sibling,
    targets,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .compiled_module import capture_interface, compile_interface
from .module_exports import EDITIONS
from .module_reexports import check_module_edges

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_partitions.csv"


def build(
    root: Path, state: State, standard: str, compiler: str
) -> tuple[Path, tuple[bool, bool]]:
    root.mkdir()
    is_clang = "clang" in run([compiler, "--version"], root).stdout.lower()
    clang_imports = []
    objects = []
    for i, (target, function) in enumerate(zip(targets(state), FUNCTIONS, strict=True)):
        stem = f"partition{i}"
        source = root / f"{stem}.cppm"
        source.write_text(partition(target, function, state[2]), encoding="utf-8")
        name = f"{FACADE}:{target}"
        if not is_clang:
            compile_interface(root, source, name, standard, compiler, output=stem)
        flags = compile_interface(
            root,
            source,
            name,
            standard,
            compiler if is_clang else "clang++",
            output=stem if is_clang else f"{stem}-clang",
        )
        clang_imports.append(flags[-1])
        objects.append(f"{stem}.o")

    primary = root / "primary.cppm"
    primary.write_text(interface(state), encoding="utf-8")
    flags = compile_interface(
        root, primary, FACADE, standard, compiler, imports=clang_imports
    )
    public = {"anchor", initializer(FACADE), *FUNCTIONS}
    export_map = root / "exports.map"
    export_map.write_text("{ global: " + "; ".join(sorted(public)) + "; local: *; };\n")
    library = root / "libprobe.so"
    run(
        [
            compiler,
            "-shared",
            "-s",
            f"-Wl,--version-script={export_map}",
            *objects,
            "provider.o",
            "-o",
            library,
        ],
        root,
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != public:
        raise ValueError((root, "unexpected ELF exports", exports))

    compile_client = [
        compiler,
        *flags,
        "-pedantic-errors",
        "-x",
        "c++",
        "-c",
        "-",
        "-o",
        "client.o",
    ]
    run(compile_client, root, PUBLIC_CLIENT)
    run([compiler, "client.o", library, "-o", "client"], root)
    run([root / "client"], root)

    sibling_flags = [*compile_client[:-1], "sibling.o"]
    selection = []
    for stem, function, expected in zip(STEMS, FUNCTIONS, state[:2], strict=True):
        accepted = []
        for variant, leaf in enumerate(LEAVES):
            target = f"{stem}.{leaf}"
            probe = run(sibling_flags, root, sibling(target, function), check=False)
            if probe.returncode == 0:
                accepted.append(variant)
            elif probe.returncode != 1 or f"{FACADE}:{target}" not in probe.stderr:
                raise ValueError((root, target, probe.stderr))
        if accepted != [int(expected)]:
            raise ValueError((root, stem, expected, accepted))
        selection.append(bool(accepted[0]))
        outside = run(
            sibling_flags,
            root,
            f"import {FACADE}:{stem}.{LEAVES[expected]};\n",
            check=False,
        )
        if outside.returncode != 1:
            raise ValueError(
                (root, stem, "accepted a direct import outside its module")
            )

    first, second = selection
    return capture_interface(root, primary, library, standard, imports=clang_imports), (
        first,
        second,
    )


def replay(root: Path, edition: str, compiler: str, *, reduced: bool) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots, outcomes = {}, {}
    for state in STATES:
        snapshots[state], outcomes[state] = build(
            root / "-".join(str(int(x)) for x in state), state, standard, compiler
        )
    canonical = {outcomes[state]: state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((bool(a), bool(b)), (bool(c), bool(d)))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(outcomes[a], outcomes[b]) for a, b in reference}:
        raise ValueError(
            "Lean schedule differs from compiler-observed partition selection"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def observed_targets(state: State) -> tuple[str, ...]:
        return tuple(f"{FACADE}:{target}" for target in targets((*outcomes[state], 0)))

    def compare(a: State, b: State) -> dict:
        return dict(
            old=a,
            new=b,
            **check_module_edges(
                snapshots[a],
                snapshots[b],
                observed_targets(a),
                observed_targets(b),
            ),
        )

    return dict(
        edition=edition,
        compiler=compiler,
        backend="clang-headers",
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        outcomes=[(state, outcomes[state]) for state in STATES],
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[outcomes[state]], state) for state in STATES if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-module-partitions-") as work:
        receipt = replay(Path(work), args.std, args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
