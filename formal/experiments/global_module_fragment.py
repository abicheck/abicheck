"""Replay importer visibility separately from a module fragment's runtime value."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from enum import StrEnum
from itertools import product
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.global_module_fragment import (
    BINARY_CLIENT,
    FUNCTION,
    IMPORTER,
    MODULE,
    STATES,
    VALUES,
    State,
    configuration,
    interface,
)
from abiforge.model.module_names import initializer
from abiforge.model.pp_global_module_fragment import (
    HEADERS as CONDITIONAL_HEADERS,
    SELECTOR,
    interface as conditional_interface,
)
from abiforge.model.pp_private_module_fragment import interface as private_interface
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .compiled_module import capture_interface, compile_interface
from .module_exports import EDITIONS, check_pair

TABLE = Path(__file__).resolve().parents[1] / "fixtures/global_module_fragment.csv"
INITIALIZER = initializer(MODULE)
Observation = tuple[bool, int]


class FragmentForm(StrEnum):
    LITERAL = "literal"
    CONDITIONAL = "conditional"
    PRIVATE = "private"


_INTERFACES = {
    FragmentForm.LITERAL: interface,
    FragmentForm.CONDITIONAL: conditional_interface,
    FragmentForm.PRIVATE: private_interface,
}


def build(
    root: Path,
    state: State,
    standard: str,
    compiler: str,
    *,
    source_text: str | None = None,
    form: FragmentForm = FragmentForm.LITERAL,
) -> tuple[Path, Observation]:
    root.mkdir()
    source, library = root / "api.cppm", root / "libprobe.so"
    if form == FragmentForm.LITERAL:
        (root / "config.hpp").write_text(configuration(state), encoding="utf-8")
    else:
        for header, value in zip(CONDITIONAL_HEADERS, VALUES, strict=True):
            (root / header).write_text(f"#define ANSWER {value}\n", encoding="utf-8")
        (root / SELECTOR).write_text(
            f"#define SELECT {int(state[1])}\n", encoding="utf-8"
        )
    source.write_text(
        _INTERFACES[form](state) if source_text is None else source_text,
        encoding="utf-8",
    )
    flags = compile_interface(root, source, MODULE, standard, compiler)
    run([compiler, "-shared", "-s", "provider.o", "-o", library], root)
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {row.split()[-1] for row in exports.splitlines()} != {FUNCTION, INITIALIZER}:
        raise ValueError((root, "unexpected ELF exports", exports))

    def link_and_run(name: str) -> int:
        run([compiler, f"{name}.o", library, "-o", name], root)
        return run([root / name], root, check=False).returncode

    compile_args = ["-pedantic-errors", "-x", "c++", "-c", "-", "-o"]
    run([compiler, f"-std={standard}", *compile_args, "linked.o"], root, BINARY_CLIENT)
    value = link_and_run("linked")
    if value != VALUES[state[1]]:
        raise ValueError((root, "binary client", value, VALUES[state[1]]))

    probe = run(
        [compiler, *flags, *compile_args, "importer.o"], root, IMPORTER, check=False
    )
    if probe.returncode != (0 if state[0] else 1) or (
        not state[0] and FUNCTION not in probe.stderr
    ):
        raise ValueError((root, "import visibility", state[0], probe.stderr))
    visible = probe.returncode == 0
    if visible and link_and_run("importer") != value:
        raise ValueError((root, "importer value differs from the binary client", value))
    return capture_interface(root, source, library, standard), (visible, value)


def replay(
    root: Path,
    edition: str,
    compiler: str,
    *,
    reduced: bool,
    form: FragmentForm = FragmentForm.LITERAL,
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots, outcomes = {}, {}
    for state in STATES:
        snapshots[state], outcomes[state] = build(
            root / "-".join(str(int(x)) for x in state),
            state,
            standard,
            compiler,
            form=form,
        )
    canonical = {outcomes[state]: state for state in STATES if state[-1] == 0}
    schedules: dict[str, list[tuple[Observation, Observation]]] = {
        "joint": [],
        "visibility": [],
    }
    with TABLE.open() as file:
        for view, a, b, c, d in csv.reader(file):
            schedules[view].append(
                ((bool(int(a)), VALUES[int(b)]), (bool(int(c)), VALUES[int(d)]))
            )
    reference = list(product(STATES, repeat=2))
    if set(schedules["joint"]) != {(outcomes[a], outcomes[b]) for a, b in reference}:
        raise ValueError("Lean joint schedule differs from the compiler observations")
    if {(a[0], b[0]) for a, b in schedules["visibility"]} != {
        (outcomes[a][0], outcomes[b][0]) for a, b in reference
    }:
        raise ValueError(
            "Lean visibility schedule differs from the compiler observations"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedules["visibility"]]
        if reduced
        else reference
    )

    def compare(a: State, b: State) -> dict:
        return dict(
            old=a,
            new=b,
            **check_pair(
                snapshots[a],
                snapshots[b],
                (outcomes[a][0],),
                (outcomes[b][0],),
                functions=(FUNCTION,),
                initializer=INITIALIZER,
            ),
        )

    return dict(
        edition=edition,
        compiler=compiler,
        backend="clang-headers",
        conditional=form == FragmentForm.CONDITIONAL,
        form=form,
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        joint_observations=len(schedules["joint"]),
        outcomes=[(state, outcomes[state]) for state in STATES],
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[outcomes[state]], state) for state in STATES if state[-1]
        ],
        value_controls=[
            compare((visible, prior, 0), (visible, not prior, 0))
            for visible, prior in product((False, True), repeat=2)
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc")
    parser.add_argument("--reduced", action="store_true")
    forms = parser.add_mutually_exclusive_group()
    for form in (FragmentForm.CONDITIONAL, FragmentForm.PRIVATE):
        forms.add_argument(f"--{form}", dest="form", action="store_const", const=form)
    parser.set_defaults(form=FragmentForm.LITERAL)
    args = parser.parse_args()
    compiler = args.cc or ("clang++" if args.form == FragmentForm.PRIVATE else "g++")
    with tempfile.TemporaryDirectory(prefix="abiforge-global-module-fragment-") as work:
        receipt = replay(
            Path(work),
            args.std,
            compiler,
            reduced=args.reduced,
            form=args.form,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
