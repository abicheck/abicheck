"""Replay module import visibility independently of the unchanged ELF exports."""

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
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
EDITIONS = ("c++20", "c++23", "c++26")


def build(
    root: Path, state: State, standard: str, compiler: str
) -> tuple[Path, tuple[bool, bool]]:
    root.mkdir()
    source, library = root / "api.cppm", root / "libprobe.so"
    source.write_text(interface(state))
    flag = f"-std={standard}"
    version = run([compiler, "--version"], root).stdout.lower()
    if "clang" in version:
        pcm = root / f"{MODULE}.pcm"
        run(
            [
                compiler,
                flag,
                "-pedantic-errors",
                "-fPIC",
                "--precompile",
                source,
                "-o",
                pcm,
            ],
            root,
        )
        run([compiler, flag, "-fPIC", "-c", pcm, "-o", "provider.o"], root)
        flags = [flag, f"-fmodule-file={MODULE}={pcm}"]
    else:
        flags = [flag, "-fmodules-ts"]
        run(
            [
                compiler,
                *flags,
                "-pedantic-errors",
                "-fPIC",
                "-x",
                "c++",
                "-c",
                source,
                "-o",
                "provider.o",
            ],
            root,
        )
    objects = ["provider.o"]
    if state[2] == 2:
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
    for name, required in zip(FUNCTIONS, state[:2], strict=True):
        result = run(compile_client, root, importer(name), check=False)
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

    snap = snapshot(
        library, [source], version="1", is_cxx=True, backend="clang", gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != "clang":
        raise ValueError(f"{root}: Clang header data unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    first, second = outcomes
    return path, (first, second)


def check_pair(
    old: Path, new: Path, before: tuple[bool, bool], after: tuple[bool, bool]
) -> dict:
    report = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    expected = [("exported_not_public", INITIALIZER, None, INITIALIZER, None)]
    verdict = "NO_CHANGE"
    for name, prior, current in zip(FUNCTIONS, before, after, strict=True):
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


def replay(root: Path, edition: str, compiler: str, *, reduced: bool) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    snapshots, outcomes = {}, {}
    for state in STATES:
        path, observed = build(
            root / "-".join(str(int(x)) for x in state), state, standard, compiler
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
    with tempfile.TemporaryDirectory(prefix="abiforge-module-exports-") as work:
        receipt = replay(Path(work), args.std, args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
