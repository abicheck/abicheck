"""Check C++26 pack-indexed returns at C-linkage exports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, ELEMENTS, GRAMMAR_HEAD
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

SHAPES = {
    "value": ("{type}", "return 0;"),
    "pointer": ("{type} *", "return nullptr;"),
    "lvalue": ("{type} &", "static api::Selected value; return value;"),
    "rvalue": (
        "{type} &&",
        "static api::Selected value; return static_cast<api::Selected &&>(value);",
    ),
}
CALLBACK_SHAPES = {
    "callback_result": ("{type} (*)(char)", "return nullptr;"),
    "callback_parameter": ("void (*)({type})", "return nullptr;"),
    "callback_pair": ("{type} (*)({type})", "return nullptr;"),
    "callback_noexcept": ("{type} (*)({type}) noexcept", "return nullptr;"),
}
TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/pack_indexing.csv"
CONTROL = "control_return"


def compile_release(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    index: int,
    spelling: int,
    *,
    callbacks: bool = False,
) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    expr = (str(index), f"0 + {index}")[spelling]
    shapes = CALLBACK_SHAPES if callbacks else SHAPES
    control_shape, control_body = (
        ("void (*)({type}) noexcept", "return nullptr;")
        if callbacks
        else ("{type}", "return 0;")
    )
    control_type = control_shape.format(type="control::Selected")
    control_expected = control_shape.format(type="short")
    header.write_text(
        "\n".join(
            [
                "#pragma once",
                f"enum : unsigned {{ Index = {expr} }};",
                "template<unsigned I, class... T> using Pick = T...[I];",
                "namespace api { using Selected = Pick<Index, int, long>; }",
                "namespace control { using Selected = Pick<0, short, char>; }",
                *(
                    f'extern "C" auto probe_{name}() -> '
                    f"{shape.format(type='api::Selected')};"
                    for name, (shape, _) in shapes.items()
                ),
                f'extern "C" auto {CONTROL}() -> {control_type};',
                "",
            ]
        ),
        encoding="utf-8",
    )
    assertions = [
        f"static_assert(__is_same(decltype(probe_{name}()), "
        f"{shape.format(type=ELEMENTS[index])}));\n"
        f"static_assert(!__is_same(decltype(probe_{name}()), "
        f"{shape.format(type=ELEMENTS[1 - index])}));"
        for name, (shape, _) in shapes.items()
    ]
    definitions = [
        f'extern "C" auto probe_{name}() -> {shape.format(type="api::Selected")} '
        f"{{ {body} }}"
        for name, (shape, body) in shapes.items()
    ]
    client = "\n".join(
        [
            '#include "api.hpp"',
            *assertions,
            f"static_assert(__is_same(decltype({CONTROL}()), {control_expected}));",
            *definitions,
            f'extern "C" auto {CONTROL}() -> {control_type} {{ {control_body} }}',
        ]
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
        client,
    )
    symbols = run(["nm", "-D", "--defined-only", library], root).stdout
    exports = {f"probe_{name}" for name in shapes} | {CONTROL}
    if {line.split()[-1] for line in symbols.splitlines()} != exports:
        raise ValueError(f"unexpected exports in {library}")
    return inspect(library, header, backend, [flag])


def replay(
    root: Path, cc: str, backend: str, *, reduced: bool = False, callbacks: bool = False
) -> dict:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    shapes = CALLBACK_SHAPES if callbacks else SHAPES
    probes = {f"probe_{name}" for name in shapes}
    states = tuple(product(range(2), repeat=2))
    releases = {
        state: compile_release(
            root / f"{state[0]}-{state[1]}",
            cc,
            flag,
            backend,
            *state,
            callbacks=callbacks,
        )
        for state in states
    }
    with TABLE.open(encoding="utf-8") as table:
        certified = [tuple(map(int, row)) for row in csv.reader(table)]
    chosen = [state for state in states if not reduced or state[1] == 0]
    rows, compact = {}, {}
    for old, new in product(chosen, repeat=2):
        findings = answer(releases[old], releases[new])["findings"]
        changed = {name for kind, name in findings if kind == "FUNC_RETURN_CHANGED"}
        expected = probes if old[0] != new[0] else set()
        if changed != expected:
            raise ValueError(
                f"{backend} {old} to {new}: expected {sorted(expected)}, got {sorted(changed)}"
            )
        for shape_id, (name, (shape, _)) in enumerate(shapes.items()):
            row = {
                "shape": name,
                "old": shape.format(type=ELEMENTS[old[0]]),
                "new": shape.format(type=ELEMENTS[new[0]]),
                "changed": f"probe_{name}" in changed,
            }
            rows[shape_id, old, new] = row
            if old[1] == new[1] == 0:
                compact[shape_id, old[0], new[0]] = row
    if len(certified) != len(compact) or set(certified) != compact.keys():
        raise ValueError("compiled compact rows differ from the Lean schedule")
    for (shape_id, old, new), row in rows.items():
        if row != compact[shape_id, old[0], new[0]]:
            raise ValueError("the compact schedule changes the observed projection")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(shapes) * len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [compact[key] for key in certified],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--callbacks", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-pack-index-returns-") as tmp:
        receipt = replay(
            Path(tmp),
            args.cc,
            args.backend,
            reduced=args.reduced,
            callbacks=args.callbacks,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
