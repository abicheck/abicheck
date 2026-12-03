"""Replay C++26 friend lists through GCC and saved abicheck consumer matrices."""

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
from abiforge.model.friend_type_lists import PACK_CONTROL, PROBES, STATES, State, header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
CONFIGURATIONS = ("text", "json")
Access = tuple[bool, bool]


def build(root: Path, cc: str, flag: str, state: State) -> tuple[Path, Path, Access]:
    _, library = build_release(root, cc, flag, header(state))
    probes = tuple(Probe(name, ("api.hpp",), body) for name, body in PROBES)
    flags = (flag, "-pedantic-errors")
    matrix = run_probe_matrix(
        ProbeSpec(
            "friend-type-lists",
            (
                ProbeConfiguration(
                    "text", cc, flags, include_dirs=(str(root),), cxx_std=26
                ),
                ProbeConfiguration(
                    "json",
                    cc,
                    (*flags, "-fdiagnostics-format=json"),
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
        diagnostic_locale="C",
    )
    observed = {}
    for probe, accepts in zip(probes, (*state[:2], True), strict=True):
        result = run(
            [cc, *flags, "-I", root, "-fsyntax-only", "-x", "c++", "-"],
            root,
            probe.render(),
            check=False,
        )
        if result.returncode != (0 if accepts else 1) or (
            not accepts and "is private" not in result.stderr
        ):
            raise ValueError((state, probe.name, result.stderr))
        observed[probe.name] = result.returncode == 0
    for result in matrix.results:
        accepted = result.object_path is not None and result.error is None
        if accepted != observed[result.probe_id] or (
            not accepted and (result.error is None or "is private" not in result.error)
        ):
            raise ValueError((state, result))
    abi, evidence = root / "snapshot.json", root / "matrix.json"
    save_snapshot(
        snapshot(
            library,
            [],
            version=root.name,
            is_cxx=True,
            backend="clang",
            gcc_options=flag,
        ),
        abi,
    )
    write_matrix_snapshot(matrix, evidence)
    return abi, evidence, (observed["first"], observed["second"])


def replay(root: Path, cc: str, *, reduced: bool) -> dict[str, object]:
    cc = resolve_driver(cc)
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    flag = f"-std={standard}"
    for granted, accepts in (("First", True), ("Second", False)):
        result = run(
            [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            PACK_CONTROL
            + f"struct First {{ int read(const Vault<{granted}>& v) {{ return v.value; }} }};\n",
            check=False,
        )
        if result.returncode != (0 if accepts else 1) or (
            not accepts and "is private" not in result.stderr
        ):
            raise ValueError((granted, result.stderr))
    releases = {
        state: build(root / f"release-{index}", cc, flag, state)
        for index, state in enumerate(STATES)
    }
    canonical = {
        access: state for state, (_, _, access) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[bool(a), bool(b)], canonical[bool(c), bool(d)])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))

    def observe(pairs: list[tuple[State, State]]) -> set[tuple[Access, Access]]:
        return {(releases[a][2], releases[b][2]) for a, b in pairs}

    projection = observe(reference)
    if observe(compact) != projection or len(compact) != len(projection):
        raise ValueError("Lean schedule differs from the ordered access outcomes")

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
            ("consumer_probe_rejected", f"{config}/{name}")
            for (name, _), was, now in zip(PROBES[:2], before, after, strict=True)
            if was and not now
            for config in CONFIGURATIONS
        )
        observed = sorted((change.kind.value, change.symbol) for change in diff.changes)
        verdict = "API_BREAK" if expected else "NO_CHANGE"
        if (diff.verdict.name, observed) != (verdict, expected):
            raise ValueError((old, new, verdict, expected, diff.verdict.name, observed))
        return dict(old=old, new=new, verdict=verdict, findings=observed)

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, access) for state, (_, _, access) in releases.items()],
        rows=[compare(a, b) for a, b in selection],
        spelling_controls=[
            compare(canonical[access], state)
            for state, (_, _, access) in releases.items()
            if state[-1]
        ],
        pack_control=[True, False],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++-15")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-friend-lists-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
