"""Verify C++26 binding spellings against frozen client outputs and source reports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from functools import partial
from itertools import product
from pathlib import Path

from abiforge.model import binding_packs, condition_declarations
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.structured_bindings import STATES, State, header, observation
from abiforge.run.single_factors import run
from abiforge.run.toolchains import (
    compiler_crashed,
    compiler_diagnostics,
    resolve_driver,
    std_flag_for_driver,
)

from .labels import build, check_pair

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
REPORT_TABLE = TABLE.with_name("structured_binding_reports.csv")


def supports_binding_attributes(root: Path, cc: str, std: str) -> bool:
    source = (
        "struct Single { int x; };\n"
        "int f(Single v) { auto& [x [[maybe_unused]]] = v; return x; }\n"
    )
    cmd = [cc, f"-std={std}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"]
    result = run(cmd, root, source, check=False)
    if result.returncode == 0:
        return True
    if not compiler_crashed(result) and any(
        "attribute list cannot appear here" in error
        or "attributes on structured bindings are a C++26 extension" in error
        or "expected ']'" in error
        for error in compiler_diagnostics(result.stderr)
    ):
        return False
    raise ValueError((cmd, source, result.stderr))


def condition_flags(root: Path, cc: str, std: str) -> tuple[str, ...]:
    source = condition_declarations.header((0, 0, 0))
    probe = [cc, f"-std={std}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"]
    strict = run(probe, root, source, check=False)
    if strict.returncode == 0:
        return ()
    if "-Wbinding-in-condition" not in strict.stderr:
        raise ValueError((cc, strict.stderr))
    # Clang 19 accepts this C++26 form as an extension.
    flag = "-Wno-binding-in-condition"
    run([*probe[:-1], flag, probe[-1]], root, source)
    return (flag,)


def replay(
    root: Path,
    cc: str,
    *,
    reduced: bool,
    condition: bool = False,
    packs: bool = False,
    pack_scope: binding_packs.ControlScope | None = None,
    pack_capture: binding_packs.CaptureMode | None = None,
    findings_only: bool = False,
) -> dict[str, object]:
    cc = resolve_driver(cc)
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    if not supports_binding_attributes(root, cc, standard):
        raise ValueError(f"{cc} does not support C++26 structured-binding attributes")
    if condition:
        spelling = condition_declarations.header
    elif pack_scope is not None:
        spelling = partial(binding_packs.control_header, scope=pack_scope)
    elif pack_capture is not None:
        spelling = partial(binding_packs.capture_header, mode=pack_capture)
    elif packs:
        spelling = binding_packs.header
    else:
        spelling = header
    flags = condition_flags(root, cc, standard) if condition else ()
    releases = {
        state: build(
            root / "-".join(map(str, state)),
            spelling(state),
            observation(state),
            standard,
            cc,
            extra_flags=flags,
        )
        for state in STATES
    }
    syntax = [
        cc,
        f"-std={standard}",
        "-pedantic-errors",
        *flags,
        "-fsyntax-only",
        "-x",
        "c++",
        "-",
    ]
    if condition:
        invalid = spelling((0, 0, 0)).replace(
            "constexpr explicit operator bool() const { return ready; }", ""
        )
        rejected = run(syntax, root, invalid, check=False)
        if rejected.returncode != 1 or "bool" not in rejected.stderr:
            raise ValueError((cc, rejected.stderr))
    elif pack_scope is not None:
        run(syntax, root, binding_packs.control_shadow(pack_scope, leak=False))
        rejected = run(
            syntax,
            root,
            binding_packs.control_shadow(pack_scope, leak=True),
            check=False,
        )
        unknown_pack = "inner" in rejected.stderr and (
            "not been declared" in rejected.stderr
            or "name of a parameter pack" in rejected.stderr
        )
        if rejected.returncode != 1 or not unknown_pack:
            raise ValueError((cc, rejected.stderr))
    elif pack_capture is not None:
        run(syntax, root, binding_packs.capture_shadow(evaluate=False))
        if pack_capture in binding_packs.INDEX_CAPTURE_MODES:
            run(syntax, root, binding_packs.indexed_capture_control())
        if pack_capture in binding_packs.INIT_CAPTURE_MODES:
            run(syntax, root, binding_packs.indexed_capture_control(init=True))
        rejected = run(
            syntax,
            root,
            binding_packs.capture_shadow(evaluate=True),
            check=False,
        )
        missing_capture = "items" in rejected.stderr and (
            "not captured" in rejected.stderr
            or "cannot be implicitly captured" in rejected.stderr
        )
        if rejected.returncode != 1 or not missing_capture:
            raise ValueError((cc, rejected.stderr))
    elif packs:
        run(syntax, root, binding_packs.middle_pack_control(index_empty=False))
        rejected = run(
            syntax,
            root,
            binding_packs.middle_pack_control(index_empty=True),
            check=False,
        )
        empty_pack_error = "cannot index an empty pack" in rejected.stderr or (
            "invalid index" in rejected.stderr and "of size 0" in rejected.stderr
        )
        if rejected.returncode != 1 or not empty_pack_error:
            raise ValueError((cc, rejected.stderr))
    canonical = {
        outcome: state for state, (_, outcome) in releases.items() if state[-1] == 0
    }
    table = REPORT_TABLE if findings_only else TABLE
    with table.open() as file:
        schedule = [
            ((1 + a, 3 + b), (1 + c, 3 + d))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    outcomes = {(releases[a][1], releases[b][1]) for a, b in reference}
    expected = (
        {before != after for before, after in outcomes} if findings_only else outcomes
    )
    observed = (
        {before != after for before, after in schedule}
        if findings_only
        else set(schedule)
    )
    if observed != expected or len(schedule) != len(expected):
        raise ValueError(f"{table.name} differs from the compiler-observed projection")
    selection = (
        [(canonical[a], canonical[b]) for a, b in schedule]
        if reduced or findings_only
        else reference
    )

    def compare(a: State, b: State) -> dict[str, object]:
        old, before = releases[a]
        new, after = releases[b]
        return dict(old=a, new=b, **check_pair(old, new, changed=before != after))

    changed_spelling_controls = []
    if reduced or findings_only:
        old, new = next((a, b) for a, b in selection if a != b)
        changed_spelling_controls = [
            compare((old[0], old[1], spelling_index), new)
            for spelling_index in (1, 2, 3)
        ]

    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        **(dict(condition=True, compiler_flags=flags) if condition else {}),
        **(dict(packs=True) if packs else {}),
        **(dict(pack_scope=pack_scope) if pack_scope is not None else {}),
        **(dict(pack_capture=pack_capture) if pack_capture is not None else {}),
        backend="clang-source",
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, outcome) for state, (_, outcome) in releases.items()],
        rows=[compare(a, b) for a, b in selection],
        changed_spelling_controls=changed_spelling_controls,
        spelling_controls=[
            compare(canonical[outcome], state)
            for state, (_, outcome) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--condition", action="store_true")
    variant.add_argument("--packs", action="store_true")
    variant.add_argument(
        "--pack-scope",
        type=binding_packs.ControlScope,
        choices=list(binding_packs.ControlScope),
    )
    variant.add_argument(
        "--pack-capture",
        type=binding_packs.CaptureMode,
        choices=list(binding_packs.CaptureMode),
    )
    schedule = parser.add_mutually_exclusive_group()
    schedule.add_argument("--reduced", action="store_true")
    schedule.add_argument("--findings-only", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-bindings-") as work:
        receipt = replay(
            Path(work),
            args.cc,
            reduced=args.reduced,
            condition=args.condition,
            packs=args.packs,
            pack_scope=args.pack_scope,
            pack_capture=args.pack_capture,
            findings_only=args.findings_only,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
