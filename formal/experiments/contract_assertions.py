"""Replay C++26 contract instantiations through compiled consumer matrices."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.model.probe_matrix import Probe, ProbeConfiguration, ProbeSpec
from abicheck.probe_harness import run_probe_matrix
from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.findings import write_matrix_snapshot
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.contract_assertions import PROBES, STATES, State, header
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .asm_declaration import build_release

TABLE = Path(__file__).resolve().parents[1] / "fixtures/contract_assertions.csv"
Outcomes = tuple[bool, bool, bool]
PROFILES = ("text", "sarif")


def build(
    root: Path, cc: str, standard: str, state: State
) -> tuple[Path, Path, Outcomes]:
    build_release(root, header(state), standard, cc, extra_flags=("-fcontracts",))
    library = root / "libprobe.so"
    flags = (f"-std={standard}", "-fcontracts", "-pedantic-errors")
    probes = tuple(Probe(name, ("api.hpp",), body) for name, body in PROBES)
    matrix = run_probe_matrix(
        ProbeSpec(
            "contract-assertions",
            (
                ProbeConfiguration(
                    "text", cc, flags, include_dirs=(str(root),), cxx_std=26
                ),
                ProbeConfiguration(
                    "sarif",
                    cc,
                    (*flags, "-fdiagnostics-format=sarif-stderr"),
                    include_dirs=(str(root),),
                    cxx_std=26,
                ),
            ),
            probes,
            release_root=str(root),
        ),
        library_name=library.name,
        version=root.name,
        work_dir=root / "probes",
        snapshot=False,
    )
    rejected = {}
    for probe, expected in zip(probes, state[:3], strict=True):
        result = run(
            [cc, *flags, "-I", root, "-fsyntax-only", "-x", "c++", "-"],
            root,
            probe.render(),
            check=False,
        )
        if result.returncode != int(expected) or (
            expected and "unavailable" not in result.stderr
        ):
            raise ValueError((state, probe.name, result.stderr))
        rejected[probe.name] = bool(result.returncode)
    for result in matrix.results:
        expected = rejected[result.probe_id]
        if expected:
            if (
                result.object_path is not None
                or not result.error
                or "api.hpp:" not in result.error
                or "unavailable" not in result.error
            ):
                raise ValueError((state, result))
        elif result.object_path is None or result.error is not None:
            raise ValueError((state, result))

    stored, matrix_file = root / "snapshot.json", root / "matrix.json"
    save_snapshot(
        snapshot(
            library,
            [],
            version=root.name,
            is_cxx=True,
            backend="clang",
            gcc_options=flags[0],
        ),
        stored,
    )
    write_matrix_snapshot(matrix, matrix_file)
    pre, post, assertion = (rejected[name] for name, _ in PROBES)
    return stored, matrix_file, (pre, post, assertion)


def replay(root: Path, cc: str, *, reduced: bool) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    releases = {
        state: build(root / f"release-{index}", cc, standard, state)
        for index, state in enumerate(STATES)
    }
    canonical = {
        rejected: state
        for state, (_, _, rejected) in releases.items()
        if state[-1] == 0
    }
    with TABLE.open() as table:
        compact = [
            (canonical[a, b, c], canonical[d, e, f])
            for a, b, c, d, e, f in (
                (bit == "1" for bit in row) for row in csv.reader(table)
            )
        ]
    reference = list(product(STATES, repeat=2))

    def observe(pairs: list[tuple[State, State]]) -> set[tuple[Outcomes, Outcomes]]:
        return {(releases[old][2], releases[new][2]) for old, new in pairs}

    outcomes = observe(reference)
    if observe(compact) != outcomes or len(compact) != len(outcomes):
        raise ValueError("Lean schedule differs from the ordered compiler outcomes")

    def compare(old: State, new: State) -> dict[str, object]:
        old_abi, old_matrix, before = releases[old]
        new_abi, new_matrix, after = releases[new]
        diff = run_compare_request(
            CompareRequest(
                InputSpec(path=old_abi),
                InputSpec(path=new_abi),
                old_probe_matrix=old_matrix,
                new_probe_matrix=new_matrix,
            )
        ).diff
        expected = sorted(
            ("consumer_probe_rejected", f"{cfg}/{name}")
            for (name, _), was, now in zip(PROBES, before, after, strict=True)
            if not was and now
            for cfg in PROFILES
        )
        actual = sorted((change.kind.value, change.symbol) for change in diff.changes)
        verdict = "API_BREAK" if expected else "NO_CHANGE"
        if (diff.verdict.name, actual) != (verdict, expected):
            raise ValueError((old, new, verdict, expected, diff.verdict.name, actual))
        return dict(old=old, new=new, verdict=verdict, findings=actual)

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, rejected) for state, (_, _, rejected) in releases.items()],
        rows=[compare(old, new) for old, new in selection],
        spelling_controls=[
            compare(canonical[rejected], state)
            for state, (_, _, rejected) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++-16")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-contract-assertions-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
