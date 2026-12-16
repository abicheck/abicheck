"""Replay module import visibility independently of the unchanged ELF exports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from enum import StrEnum
from itertools import product
from pathlib import Path

from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.module_declaration import interface as attributed_interface
from abiforge.model.module_exports import (
    FUNCTIONS,
    INITIALIZER,
    LINK_CLIENT,
    MODULE,
    STATES,
    State,
    implementation,
    importer,
    interface,
)
from abiforge.model.module_line_directives import interface as line_directive_interface
from abiforge.model.namespaced_module_exports import (
    importer as namespaced_importer,
    interface as namespaced_interface,
)
from abiforge.model.private_module_fragment import interface as private_interface
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .compiled_module import capture_interface, compile_interface

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
EDITIONS = ("c++20", "c++23", "c++26")


class ModuleForm(StrEnum):
    EXPORTS = "exports"
    PRIVATE_FRAGMENT = "private-fragment"
    ATTRIBUTED = "declaration-attributes"
    NAMESPACED = "namespaced"
    LINE_DIRECTIVES = "line-directives"


_INTERFACES = {
    ModuleForm.EXPORTS: interface,
    ModuleForm.PRIVATE_FRAGMENT: private_interface,
    ModuleForm.ATTRIBUTED: attributed_interface,
    ModuleForm.NAMESPACED: namespaced_interface,
    ModuleForm.LINE_DIRECTIVES: line_directive_interface,
}


def build(
    root: Path,
    state: State,
    standard: str,
    compiler: str,
    *,
    form: ModuleForm = ModuleForm.EXPORTS,
) -> tuple[Path, tuple[bool, bool]]:
    root.mkdir()
    source, library = root / "api.cppm", root / "libprobe.so"
    source.write_text(_INTERFACES[form](state))
    if form == ModuleForm.LINE_DIRECTIVES and state[2]:
        # The compiler validates the presumed locations. Keep the instrumentation
        # out of the separate comparison of module export visibility.
        compile_interface(root, source, MODULE, standard, compiler, output="location")
        source.write_text(
            line_directive_interface(state, include_location_assertions=False)
        )
    flag = f"-std={standard}"
    flags = compile_interface(root, source, MODULE, standard, compiler)
    objects = ["provider.o"]
    if state[2] == 2 and form == ModuleForm.EXPORTS:
        source_impl = root / "implementation.cpp"
        source_impl.write_text(implementation())
        run(
            [compiler, flag, "-fPIC", "-c", source_impl, "-o", "implementation.o"], root
        )
        objects.append("implementation.o")
    run([compiler, "-shared", "-s", *objects, "-o", library], root)
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != {*FUNCTIONS, INITIALIZER}:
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
    outcomes = []
    client_source = namespaced_importer if form == ModuleForm.NAMESPACED else importer
    for name, required in zip(FUNCTIONS, state[:2], strict=True):
        result = run(compile_client, root, client_source(name), check=False)
        if result.returncode != (0 if required else 1) or (
            not required and name not in result.stderr
        ):
            raise ValueError((root, name, required, result.stderr))
        if required:
            run([compiler, "client.o", library, "-o", "importer"], root)
            run([root / "importer"], root)
        outcomes.append(result.returncode == 0)
    run(
        [compiler, flag, "-x", "c++", "-c", "-", "-o", "binary-client.o"],
        root,
        LINK_CLIENT,
    )
    run([compiler, "binary-client.o", library, "-o", "binary-client"], root)
    run([root / "binary-client"], root)

    first, second = outcomes
    return capture_interface(root, source, library, standard), (first, second)


def check_pair(
    old: Path,
    new: Path,
    before: tuple[bool, ...],
    after: tuple[bool, ...],
    *,
    functions: tuple[str, ...] = FUNCTIONS,
    initializer: str = INITIALIZER,
) -> dict:
    report = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    expected = [("exported_not_public", initializer, None, initializer, None)]
    verdict = "NO_CHANGE"
    for name, prior, current in zip(functions, before, after, strict=True):
        if prior and not current:
            verdict = "API_BREAK"
            expected.append(
                (
                    "func_removed",
                    name,
                    "exported",
                    "not exported",
                    "declaration_removed_export_kept",
                )
            )
        if current and not prior:
            if verdict == "NO_CHANGE":
                verdict = "COMPATIBLE"
            expected.append(("func_added", name, "not exported", "exported", None))
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value, c.modulation_reason)
        for c in report.changes
    )
    if (report.verdict.name, findings) != (verdict, sorted(expected)):
        raise ValueError(
            (
                old.parent.name,
                new.parent.name,
                (verdict, expected),
                (report.verdict.name, findings),
            )
        )
    return dict(verdict=verdict, findings=findings)


def replay(
    root: Path,
    edition: str,
    compiler: str,
    *,
    reduced: bool,
    form: ModuleForm = ModuleForm.EXPORTS,
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots, outcomes = {}, {}
    for state in STATES:
        path, observed = build(
            root / "-".join(str(int(x)) for x in state),
            state,
            standard,
            compiler,
            form=form,
        )
        snapshots[state], outcomes[state] = path, observed
    canonical = {outcomes[state]: state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((bool(a), bool(b)), (bool(c), bool(d)))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(outcomes[a], outcomes[b]) for a, b in reference}:
        raise ValueError("Lean schedule differs from observed importer visibility")
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        return dict(
            old=a,
            new=b,
            **check_pair(snapshots[a], snapshots[b], outcomes[a], outcomes[b]),
        )

    controls = [
        compare(canonical[outcomes[state]], state) for state in STATES if state[-1]
    ]
    return dict(
        edition=edition,
        compiler=compiler,
        backend="clang-headers",
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        outcomes=[(state, outcomes[state]) for state in STATES],
        rows=[compare(a, b) for a, b in selected],
        **{
            "placement_controls"
            if form == ModuleForm.PRIVATE_FRAGMENT
            else "spelling_controls": controls
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc")
    parser.add_argument("--reduced", action="store_true")
    forms = parser.add_mutually_exclusive_group()
    for form in (
        ModuleForm.PRIVATE_FRAGMENT,
        ModuleForm.ATTRIBUTED,
        ModuleForm.NAMESPACED,
        ModuleForm.LINE_DIRECTIVES,
    ):
        forms.add_argument(f"--{form}", dest="form", action="store_const", const=form)
    parser.set_defaults(form=ModuleForm.EXPORTS)
    args = parser.parse_args()
    compiler = args.cc or (
        "clang++" if args.form == ModuleForm.PRIVATE_FRAGMENT else "g++"
    )
    with tempfile.TemporaryDirectory(prefix="abiforge-module-exports-") as work:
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
