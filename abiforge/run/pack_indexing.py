"""Replay the C++26 concrete pack-index alias rule and its spelling reduction."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import (
    CONTROL_SYMBOL,
    EDITION,
    ELEMENTS,
    GRAMMAR_HEAD,
    SHAPES,
    header,
)
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/pack_indexing.csv"
PROBE_SYMBOLS = frozenset(f"probe_{shape}" for shape in SHAPES)


def _compile_release(
    root: Path, cc: str, flag: str, backend: str, index: int, spelling: int
) -> AbiSnapshot:
    root.mkdir()
    api = root / "api.hpp"
    api.write_text(header(index, spelling))
    library = root / "libprobe.so"
    definitions = "\n".join(
        declaration.removesuffix(";") + " {}"
        for declaration in api.read_text().splitlines()
        if declaration.startswith('extern "C"')
    )
    run(
        [
            cc,
            flag,
            "-pedantic-errors",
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
        '#include "api.hpp"\n' + definitions,
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != PROBE_SYMBOLS | {
        CONTROL_SYMBOL
    }:
        raise ValueError(f"unexpected exports in {library}")

    for client_index, shape in product(range(len(ELEMENTS)), SHAPES):
        parameter = SHAPES[shape].format(type=ELEMENTS[client_index])
        client = (
            '#include "api.hpp"\n'
            f"using Expected = void (*)({parameter});\n"
            f'static_assert(__is_same(decltype(&probe_{shape}), Expected), "pack_index_client");\n'
            'static_assert(__is_same(control::Selected, short), "pack_index_control");\n'
            "using Control = void (*)(int, void (*)(short));\n"
            f'static_assert(__is_same(decltype(&{CONTROL_SYMBOL}), Control), "pack_index_control");\n'
        )
        outcome = run(
            [cc, flag, "-pedantic-errors", "-x", "c++", "-fsyntax-only", "-"],
            root,
            client,
            check=False,
        )
        if client_index == index:
            if outcome.returncode:
                raise ValueError(outcome.stderr)
        elif outcome.returncode != 1 or "pack_index_client" not in outcome.stderr:
            raise ValueError(
                f"expected only the wrong-type assertion to fail: {outcome.stderr}"
            )

    snap = inspect(library, api, backend, [flag], castxml_compiler=cc)
    aliases = snap.declarations.typedefs_qualified
    for name, expected in (
        ("fixture::Selected", ELEMENTS[index]),
        ("control::Selected", "short"),
    ):
        if aliases.get(name) != expected:
            raise ValueError(
                f"{backend} extracted {aliases.get(name)!r} for {name}, expected {expected}"
            )
    return snap


def replay(
    root: Path, cc: str, backend: str, *, reduced: bool = False
) -> dict[str, Any]:
    """Validate all spellings, then compare the selected release pairs."""
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    states = tuple(product(range(len(ELEMENTS)), range(2)))
    releases = {
        state: _compile_release(
            root / f"{state[0]}-{state[1]}", cc, flag, backend, *state
        )
        for state in states
    }
    with TABLE.open() as table:
        certified = [tuple(map(int, row)) for row in csv.reader(table)]
    chosen = tuple(state for state in states if not reduced or state[1] == 0)
    observations, compact = {}, {}
    for old, new in product(chosen, repeat=2):
        observed = answer(releases[old], releases[new])
        alias_change = ("TYPEDEF_BASE_CHANGED", "Selected") in observed["findings"]
        if alias_change != (old[0] != new[0]):
            raise ValueError(
                f"{backend} {old} to {new}: unexpected alias result {observed}"
            )
        changed = {
            symbol
            for kind, symbol in observed["findings"]
            if kind == "FUNC_PARAMS_CHANGED"
        }
        expected = PROBE_SYMBOLS if old[0] != new[0] else frozenset()
        if changed != expected:
            raise ValueError(
                f"{backend} {old} to {new}: expected {sorted(expected)}, got {sorted(changed)}"
            )
        for shape_id, shape in enumerate(SHAPES):
            row = {
                "shape": shape,
                "old": ELEMENTS[old[0]],
                "new": ELEMENTS[new[0]],
                "alias_change": alias_change,
                "parameter_change": f"probe_{shape}" in changed,
            }
            key = shape_id, old[0], new[0]
            observations[shape_id, old, new] = row
            if old[1] == new[1] == 0:
                compact[key] = row
    if len(certified) != len(compact) or set(certified) != compact.keys():
        raise ValueError("compiled compact rows differ from the Lean schedule")
    for (shape_id, old, new), row in observations.items():
        if row != compact[shape_id, old[0], new[0]]:
            raise ValueError("the compact schedule changes the observed projection")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reduced": reduced,
        "reference_scenarios": len(SHAPES) * len(states) ** 2,
        "compact_scenarios": len(compact),
        "executed_scenarios": len(observations),
        "compact_rows": [compact[key] for key in certified],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
