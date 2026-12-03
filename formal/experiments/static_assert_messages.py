"""Replay dependent assertion diagnostics and compare saved compiler evidence."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from dataclasses import dataclass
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
from abiforge.model.static_assert_messages import PROBES, STATES, State, header, reason
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
Acceptance = tuple[bool, bool]


@dataclass(frozen=True)
class Release:
    abi: Path
    matrix: Path
    accepted: Acceptance


def build(root: Path, state: State, compiler: str, flag: str) -> Release:
    _, library = build_release(root, compiler, flag, header(state))
    probes = tuple(Probe(name, ("api.hpp",), body) for name, body in PROBES)
    flags = (flag, "-pedantic-errors")
    configuration = ProbeConfiguration(
        "strict",
        compiler,
        (*flags, "-fdiagnostics-color=always"),
        include_dirs=(str(root),),
        cxx_std=26,
    )
    matrix = run_probe_matrix(
        ProbeSpec(
            "static-assert-messages", (configuration,), probes, release_root=str(root)
        ),
        library_name=library.name,
        version=root.name,
        work_dir=root / "probes",
        snapshot=False,
        diagnostic_locale="C",
    )
    observed = []
    for probe, case, expected in zip(
        probes, matrix.results, (*state[:2], True), strict=True
    ):
        result = run(
            [compiler, *flags, "-I", root, "-fsyntax-only", "-x", "c++", "-"],
            root,
            probe.render(),
            check=False,
        )
        if result.returncode != (0 if expected else 1):
            raise ValueError((state, probe.name, result.stderr))
        accepted = result.returncode == 0
        if accepted != (case.object_path is not None and case.error is None):
            raise ValueError((state, probe.name, case.error, result.stderr))
        if not accepted:
            message = reason(probe.name, state[-1])
            if (
                "static assertion failed" not in result.stderr
                or message not in result.stderr
                or case.error is None
                or "static assertion failed" not in case.error
                or message not in case.error
                or "\x1b" in case.error
            ):
                raise ValueError((state, probe.name, case.error, result.stderr))
        observed.append(accepted)

    abi_path, matrix_path = root / "snapshot.json", root / "matrix.json"
    save_snapshot(
        snapshot(
            library,
            [],
            version=root.name,
            is_cxx=True,
            backend="clang",
            gcc_options=flag,
        ),
        abi_path,
    )
    write_matrix_snapshot(matrix, matrix_path)
    first, second, _ = observed
    return Release(abi_path, matrix_path, (first, second))


def check_pair(old: Release, new: Release) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old.abi),
            InputSpec(path=new.abi),
            old_probe_matrix=old.matrix,
            new_probe_matrix=new.matrix,
        )
    ).diff
    expected = [
        ("consumer_probe_rejected", f"strict/{name}")
        for (name, _), before, after in zip(
            PROBES[:2], old.accepted, new.accepted, strict=True
        )
        if before and not after
    ]
    findings = [(c.kind.value, c.symbol) for c in diff.changes]
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, verdict, expected, diff.verdict.name, findings))
    return dict(verdict=verdict, findings=findings)


def replay(root: Path, compiler: str, *, reduced: bool) -> dict[str, object]:
    compiler = resolve_driver(compiler)
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{compiler} cannot select C++26")
    flag = f"-std={standard}"
    invalid = run(
        [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "static_assert(true, 17);\n",
        check=False,
    )
    if invalid.returncode != 1 or "error:" not in invalid.stderr:
        raise ValueError((compiler, invalid.stderr))

    releases = {
        state: build(root / f"release-{index}", state, compiler, flag)
        for index, state in enumerate(STATES)
    }
    canonical = {
        release.accepted: state for state, release in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[bool(a), bool(b)], canonical[bool(c), bool(d)])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))

    def observe(rows: list[tuple[State, State]]) -> set[tuple[Acceptance, Acceptance]]:
        return {(releases[a].accepted, releases[b].accepted) for a, b in rows}

    projection = observe(reference)
    if observe(compact) != projection or len(compact) != len(projection):
        raise ValueError("Lean schedule differs from observed consumer acceptance")

    def compare(old: State, new: State) -> dict[str, object]:
        return dict(old=old, new=new, **check_pair(releases[old], releases[new]))

    selected = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([compiler, "--version"], root).stdout.splitlines()[0],
        outcomes=[(state, release.accepted) for state, release in releases.items()],
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[release.accepted], state)
            for state, release in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-assert-messages-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
