"""Check direct named import edges against frozen importers and stable ELF exports."""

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
from abiforge.model.module_names import initializer
from abiforge.model.module_reexports import (
    FACADE,
    FUNCTIONS,
    STATES,
    TARGETS,
    State,
    dependency,
    importer,
    interface,
)
from abiforge.model.pp_import import interface as pp_interface
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .compiled_module import capture_interface, compile_interface
from .module_exports import EDITIONS

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_reexports.csv"


def build(
    root: Path,
    state: State,
    standard: str,
    compiler: str,
    *,
    alternate_path: bool = False,
    facade_source: str | None = None,
    anchor: bool = True,
) -> tuple[Path, tuple[bool, bool]]:
    root.mkdir()
    is_clang = "clang" in run([compiler, "--version"], root).stdout.lower()
    clang_imports = []
    objects = []
    for index, (module, function) in enumerate(zip(TARGETS, FUNCTIONS, strict=True)):
        stem = f"dependency{index}"
        source = root / f"{stem}.cppm"
        text = dependency(module, function)
        if alternate_path and index == 1:
            declaration, _, body = text.partition("\n")
            text = f"{declaration}\nexport import {TARGETS[0]};\n{body}"
        source.write_text(text, encoding="utf-8")
        if not is_clang:
            compile_interface(root, source, module, standard, compiler, output=stem)
        # The checker exercises Clang headers for both independent provider compilers.
        flags = compile_interface(
            root,
            source,
            module,
            standard,
            compiler if is_clang else "clang++",
            imports=clang_imports,
            output=stem if is_clang else f"{stem}-clang",
        )
        clang_imports.append(flags[-1])
        objects.append(f"{stem}.o")

    source = root / "facade.cppm"
    source.write_text(
        interface(state) if facade_source is None else facade_source, encoding="utf-8"
    )
    flags = compile_interface(
        root, source, FACADE, standard, compiler, imports=clang_imports
    )
    library = root / "libprobe.so"
    run([compiler, "-shared", "-s", *objects, "provider.o", "-o", library], root)
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    expected_exports = {*FUNCTIONS, *(initializer(name) for name in (*TARGETS, FACADE))}
    if anchor:
        expected_exports.add("anchor")
    if {line.split()[-1] for line in exports.splitlines()} != expected_exports:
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
    expected_visibility = state[0] or (alternate_path and state[1]), state[1]
    for function, visible in zip(FUNCTIONS, expected_visibility, strict=True):
        result = run(compile_client, root, importer(function), check=False)
        if result.returncode != (0 if visible else 1) or (
            not visible and function not in result.stderr
        ):
            raise ValueError((root, function, visible, result.stderr))
        if visible:
            run([compiler, "client.o", library, "-o", "importer"], root)
            run([root / "importer"], root)
        outcomes.append(result.returncode == 0)
    first, second = outcomes
    return capture_interface(root, source, library, standard, imports=clang_imports), (
        first,
        second,
    )


def check_pair(
    old: Path,
    new: Path,
    before: tuple[bool, bool],
    after: tuple[bool, bool],
) -> dict:
    return check_module_edges(
        old,
        new,
        tuple(name for name, visible in zip(TARGETS, before, strict=True) if visible),
        tuple(name for name, visible in zip(TARGETS, after, strict=True) if visible),
    )


def check_module_edges(
    old: Path, new: Path, before: tuple[str, ...], after: tuple[str, ...]
) -> dict:
    report = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    expected = [
        ("module_reexport_removed", f"{FACADE} -> {target}", target, None)
        for target in before
        if target not in after
    ] + [
        ("module_reexport_added", f"{FACADE} -> {target}", None, target)
        for target in after
        if target not in before
    ]
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value)
        for c in report.changes
        if c.kind.value != "exported_not_public"
    )
    verdict = "COMPATIBLE_WITH_RISK" if expected else "NO_CHANGE"
    if (report.verdict.name, findings) != (verdict, sorted(expected)):
        raise ValueError(
            (
                old.parent.name,
                new.parent.name,
                verdict,
                expected,
                report.verdict,
                findings,
            )
        )
    return dict(verdict=verdict, findings=findings)


def replay(
    root: Path,
    edition: str,
    compiler: str,
    *,
    reduced: bool,
    preprocessed: bool = False,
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
            facade_source=pp_interface(state) if preprocessed else None,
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
            "Lean schedule differs from compiler-observed importer visibility"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        return dict(
            old=a,
            new=b,
            **check_pair(snapshots[a], snapshots[b], outcomes[a], outcomes[b]),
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
    parser.add_argument("--pp-import", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-module-reexports-") as work:
        receipt = replay(
            Path(work),
            args.std,
            args.cc,
            reduced=args.reduced,
            preprocessed=args.pp_import,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
