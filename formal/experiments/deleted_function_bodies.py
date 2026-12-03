"""Compare C++26 deleted functions using independent compiler call probes."""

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
from abiforge.model.deleted_function_bodies import (
    CALLS,
    MESSAGES,
    STATES,
    SYMBOLS,
    State,
    header,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import (
    compiler_crashed,
    compiler_diagnostics,
    resolve_driver,
    std_flag_for_driver,
)

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
INVALID_MESSAGES = (r'"forge \x41"', r'"forge \e"', 'u8"forge"')
Callability = tuple[bool, bool]


def supports_deletion_messages(root: Path, compiler: str, flag: str) -> bool:
    source = 'void f() = delete("probe");\n'
    cmd = [compiler, flag, "-pedantic-errors", "-x", "c++", "-fsyntax-only", "-"]
    result = run(cmd, root, source, check=False)
    if result.returncode == 0:
        return True
    if not compiler_crashed(result) and any(
        "expected ';' after delete" in diagnostic
        or "expected ',' or ';' before '(' token" in diagnostic
        or "deleted function with a message is a C++26 extension" in diagnostic
        for diagnostic in compiler_diagnostics(result.stderr)
    ):
        return False
    raise ValueError((cmd, source, result.stderr))


def capture(root: Path, api: Path, library: Path, flag: str) -> Path:
    snap = snapshot(
        library, [api], version="1", is_cxx=True, backend="clang", gcc_options=flag
    )
    if not snap.from_headers or snap.ast_producer != "clang":
        raise ValueError(f"{root}: Clang header evidence unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path


def build(
    root: Path, state: State, compiler: str, flag: str
) -> tuple[Path, Callability]:
    api, library = build_release(root, compiler, flag, header(state))
    outcomes = []
    message = MESSAGES[state[-1]]
    for expression, available in zip(CALLS, state[:2], strict=True):
        result = run(
            [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            f'#include "api.hpp"\nint use() {{ return {expression}; }}\n',
            check=False,
        )
        errors = compiler_diagnostics(result.stderr)
        diagnostics = compiler_diagnostics(result.stderr, include_notes=True)
        if (
            compiler_crashed(result)
            or result.returncode != (0 if available else 1)
            or (
                not available
                and (
                    not any("deleted function" in error for error in errors)
                    or not any(message in d.replace(r"\t", "\t") for d in diagnostics)
                )
            )
        ):
            raise ValueError((state, expression, result.stderr))
        outcomes.append(result.returncode == 0)
    first, second = outcomes
    return capture(root, api, library, flag), (first, second)


def check_pair(
    old: Path, new: Path, before: Callability, after: Callability
) -> dict[str, object]:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="public"
        )
    ).diff
    expected = sorted(
        (
            "func_deleted",
            symbol,
            "callable",
            "deleted",
            "func_deleted.unexported_header",
        )
        for symbol, a, b in zip(SYMBOLS, before, after, strict=True)
        if a and not b
    )
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value, c.modulation_rule)
        for c in diff.changes
    )
    verdict = "API_BREAK" if expected else "NO_CHANGE"
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError(
            (
                old.parent.name,
                new.parent.name,
                (verdict, expected),
                (diff.verdict.name, findings),
            )
        )
    return dict(verdict=verdict, findings=findings)


def replay(root: Path, compiler: str, *, reduced: bool) -> dict[str, object]:
    compiler = resolve_driver(compiler)
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{compiler} cannot select C++26")
    flag = f"-std={standard}"
    if not supports_deletion_messages(root, compiler, flag):
        raise ValueError(f"{compiler} does not support C++26 deleted-function messages")
    for message in INVALID_MESSAGES:
        result = run(
            [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            root,
            f"void rejected() = delete({message});\n",
            check=False,
        )
        if (
            result.returncode != 1
            or compiler_crashed(result)
            or not compiler_diagnostics(result.stderr)
        ):
            raise ValueError((compiler, message, result.stderr))
    releases = {
        state: build(root / f"release-{index}", state, compiler, flag)
        for index, state in enumerate(STATES)
    }
    canonical = {
        observed: state for state, (_, observed) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as file:
        compact = [
            (canonical[bool(a), bool(b)], canonical[bool(c), bool(d)])
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))

    def observation(old: State, new: State) -> tuple[Callability, Callability]:
        return releases[old][1], releases[new][1]

    projected = {observation(old, new) for old, new in reference}
    if (
        len(compact) != len(projected)
        or {observation(old, new) for old, new in compact} != projected
    ):
        raise ValueError("Lean schedule differs from observed callability")

    def compare(old: State, new: State) -> dict[str, object]:
        return dict(
            old=old,
            new=new,
            **check_pair(releases[old][0], releases[new][0], *observation(old, new)),
        )

    selected = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([compiler, "--version"], root).stdout.splitlines()[0],
        backend="clang",
        rejected_messages=INVALID_MESSAGES,
        outcomes=[(state, releases[state][1]) for state in STATES],
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[compare(old, new) for old, new in selected],
        spelling_controls=[
            compare(canonical[observed], state)
            for state, (_, observed) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-deleted-body-") as work:
        receipt = replay(Path(work), args.cc, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
