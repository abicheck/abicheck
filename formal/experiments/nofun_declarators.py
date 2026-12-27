"""Replay nested nofun declarators against compiler-checked return types."""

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
from abiforge.model.nofun_declarators import CASTXML_TYPES, TYPES, header
from abiforge.model.simple_template_names import STATES, SYMBOLS, State
from abiforge.run.single_factors import run
from abiforge.run.toolchains import (
    compiler_crashed,
    compiler_diagnostics,
    resolve_driver,
    std_flag_for_driver,
)

from .simple_template_names import ReturnTypes, build

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
POINTER_DEPTHS = ("1", "0")
#: A pointer and a reference to a function are one address in one register, so a
#: built caller reads either. CastXML's spelling lets the checker prove that;
#: Clang's trailing return type does not, and an unproven retype stays a break.
CHANGED = {"castxml": "API_BREAK", "clang": "BREAKING"}


def compare(
    old: tuple[Path, ReturnTypes], new: tuple[Path, ReturnTypes], backend: str
) -> dict[str, object]:
    spellings = CASTXML_TYPES if backend == "castxml" else TYPES
    expected = sorted(
        (kind, symbol, values[before], values[after])
        for symbol, before, after in zip(SYMBOLS, old[1], new[1], strict=True)
        if before != after
        for kind, values in (
            ("func_return_changed", spellings),
            ("return_pointer_level_changed", POINTER_DEPTHS),
        )
    )
    verdict = CHANGED[backend] if expected else "NO_CHANGE"
    result = run_compare_request(
        CompareRequest(InputSpec(path=old[0]), InputSpec(path=new[0]), depth="headers")
    ).diff
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in result.changes
    )
    if (result.verdict.name, findings) != (verdict, expected):
        raise ValueError((old, new, verdict, expected, result.verdict.name, findings))
    return dict(verdict=verdict, findings=findings)


def replay(root: Path, cc: str, backend: str, *, reduced: bool) -> dict[str, object]:
    cc = resolve_driver(cc)
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    flag = f"-std={standard}"
    invalid = run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "auto invalid() -> int(int);\n",
        check=False,
    )
    if (
        invalid.returncode != 1
        or compiler_crashed(invalid)
        or not any(
            "function cannot return function type" in error
            or "declared as function returning a function" in error
            for error in compiler_diagnostics(invalid.stderr)
        )
    ):
        raise ValueError((cc, invalid.stderr))
    releases = {
        state: build(
            root / f"release-{i}",
            state,
            cc,
            flag,
            backend,
            make_header=header,
            types=TYPES,
        )
        for i, state in enumerate(STATES)
    }
    canonical = {
        answer: state for state, (_, answer) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[a, b], canonical[c, d])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    outcomes = {(releases[a][1], releases[b][1]) for a, b in reference}
    if {(releases[a][1], releases[b][1]) for a, b in compact} != outcomes or len(
        compact
    ) != len(outcomes):
        raise ValueError("Lean schedule differs from the observed return types")

    def row(a: State, b: State) -> dict[str, object]:
        return dict(old=a, new=b, **compare(releases[a], releases[b], backend))

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend=backend,
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, answer) for state, (_, answer) in releases.items()],
        rows=[row(a, b) for a, b in selection],
        spelling_controls=[
            row(canonical[answer], state)
            for state, (_, answer) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-nofun-declarators-") as work:
        receipt = replay(Path(work), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
