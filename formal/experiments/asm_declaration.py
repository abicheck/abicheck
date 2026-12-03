"""Replay basic assembly string spellings through compilers and saved snapshots."""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import re
import tempfile
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.compare_policy import compare_snapshots
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model.asm_declaration import CLIENT, SPELLINGS, SUBJECT, header
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/asm_declaration.csv"
STATES = tuple(itertools.product((1, 2), SPELLINGS))
_INSTRUCTION = re.compile(r"^\s*[0-9a-f]+:\s+([0-9a-f ]+)\t", re.MULTILINE)


def build_release(
    root: Path,
    declaration: str,
    standard: str,
    compiler: str,
    *,
    extra_flags: tuple[str, ...] = (),
) -> None:
    root.mkdir()
    (root / "api.hpp").write_text(declaration)
    provider = root / "provider.cpp"
    provider.write_text('#include "api.hpp"\nextern "C" int anchor() { return 0; }\n')
    flags = [f"-std={standard}", "-pedantic-errors", *extra_flags]
    compile_args = [compiler, *flags, "-fPIC", "-c", str(provider), "-o", "provider.o"]
    run(compile_args, root)
    run([compiler, "-shared", "provider.o", "-o", "libprobe.so"], root)
    exports = run(["nm", "-D", "--defined-only", "libprobe.so"], root).stdout
    if [line.split()[-1] for line in exports.splitlines()] != ["anchor"]:
        raise ValueError((root, exports))
    (root / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(root), "file": str(provider), "arguments": compile_args}]
        )
    )


def count_nops(root: Path, standard: str, compiler: str) -> int:
    run(
        [
            compiler,
            f"-std={standard}",
            "-pedantic-errors",
            "-O2",
            "-x",
            "c++",
            "-",
            "-c",
            "-o",
            "consumer.o",
        ],
        root,
        CLIENT,
    )
    assembly = run(["objdump", "-d", "--disassemble=consumer", "consumer.o"], root)
    opcodes = [opcode.strip() for opcode in _INSTRUCTION.findall(assembly.stdout)]
    # A compiler's CET entry marker is independent of the inline asm payload.
    if opcodes[:1] == ["f3 0f 1e fa"]:
        opcodes = opcodes[1:]
    if opcodes not in (["90", "c3"], ["90", "90", "c3"]):
        raise ValueError((root, assembly.stdout))
    return len(opcodes) - 1


def capture(root: Path, standard: str) -> Path:
    snap = snapshot(
        root / "libprobe.so",
        [root / "api.hpp"],
        version="1",
        is_cxx=True,
        backend="clang",
        gcc_options=f"-std={standard}",
        sources=root,
        build_info=root / "compile_commands.json",
    )
    if not snap.from_headers or snap.ast_producer != "clang":
        raise ValueError(f"{root}: Clang header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path


def compare(old: Path, new: Path, *, changed: bool) -> dict:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old),
            InputSpec(path=new),
            depth="source",
            contract="all",
        )
    ).diff
    findings = sorted([change.kind.value, change.symbol] for change in diff.changes)
    expected = (
        ("COMPATIBLE_WITH_RISK", [["inline_body_changed", SUBJECT]])
        if changed
        else ("NO_CHANGE", [])
    )
    if (diff.verdict.name, findings) != expected:
        raise ValueError((old, new, diff.verdict.name, findings, expected))
    return dict(verdict=diff.verdict.name, findings=findings)


def replay(
    root: Path, standard: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    snapshots, header_snapshots, counts = {}, {}, {}
    for state in STATES:
        release = root / f"{state[0]}-{state[1]}"
        build_release(release, header(state), standard, compiler)
        counts[state] = count_nops(release, standard, compiler)
        if counts[state] != state[0]:
            raise ValueError((state, counts[state]))
        snapshots[state] = capture(release, standard)
        header_view = snapshot(
            release / "libprobe.so",
            [release / "api.hpp"],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=f"-std={standard}",
        )
        if not header_view.from_headers or header_view.ast_producer != backend:
            raise ValueError(f"{release}: {backend} header evidence unavailable")
        header_snapshots[state] = header_view

    with TABLE.open() as file:
        canonical = [tuple(map(int, row)) for row in csv.reader(file)]
    reference = list(itertools.product(STATES, repeat=2))
    if set(canonical) != {(counts[old], counts[new]) for old, new in reference}:
        raise ValueError("Lean schedule differs from the compiled observation set")
    pairs = (
        [((old, "ordinary"), (new, "ordinary")) for old, new in canonical]
        if reduced
        else reference
    )
    for old, new in pairs:
        result = compare_snapshots(header_snapshots[old], header_snapshots[new])
        if result.verdict.name != "NO_CHANGE" or result.changes:
            raise ValueError((old, new, backend, result.verdict.name, result.changes))
    rows = [
        dict(
            old=old,
            new=new,
            **compare(
                snapshots[old], snapshots[new], changed=counts[old] != counts[new]
            ),
        )
        for old, new in pairs
    ]
    controls = [
        dict(
            old=(count, "ordinary"),
            new=(count, spelling),
            **compare(
                snapshots[count, "ordinary"], snapshots[count, spelling], changed=False
            ),
        )
        for count, spelling in STATES
        if spelling != "ordinary"
    ]
    return dict(
        compiler=compiler,
        standard=standard,
        header_frontend=backend,
        source_frontend="clang",
        reference_scenarios=len(reference),
        executed_scenarios=len(rows),
        compact_rows=canonical,
        rows=rows,
        spelling_controls=controls,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--std",
        choices=("c++11", "c++14", "c++17", "c++20", "c++23", "c++26"),
        default="c++23",
    )
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    standard = std_flag_for_driver(args.cc, STANDARD_BY_NAME[args.std])
    if standard is None:
        parser.error(f"{args.cc} does not support {args.std}")
    with tempfile.TemporaryDirectory(prefix="abiforge-basic-asm-") as work:
        receipt = replay(
            Path(work), standard, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(
        json.dumps({"edition": args.std, **receipt}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
