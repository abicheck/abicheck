"""Replay exception specs on standalone function and member pointer aliases."""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

EDITIONS = ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26")
SPELLINGS = (
    "",
    "noexcept(false)",
    "noexcept(0)",
    "noexcept",
    "noexcept(true)",
    "noexcept(1)",
)
PROFILES = (
    ("free", "", ""),
    ("lvalue", "Owner::", "const &"),
    ("rvalue", "Owner::", "&&"),
)
SCHEDULE = Path(__file__).resolve().parents[2] / "formal/fixtures/callable_aliases.csv"
ALIAS_FINDINGS = {"TYPEDEF_BASE_CHANGED", "HANDLE_TYPE_CHANGED"}
SYMBOL = "stable_alias_surface"
RECEIVERS = ("", "&", "&&")


def _pointer(form, name, owner, receiver, spec, *, outer="", param="int"):
    declarator_name = "" if form == "using" else f" {name}"
    declarator = f"int ({owner}*{outer}{declarator_name})({param})"
    target = " ".join(part for part in (declarator, receiver, spec) if part)
    return f"using {name} = {target};" if form == "using" else f"typedef {target};"


def _spec_pairs(reduced):
    if not reduced:
        return list(itertools.product(range(len(SPELLINGS)), repeat=2))
    with SCHEDULE.open(encoding="utf-8", newline="") as table:
        return [tuple(map(int, row)) for row in csv.reader(table)]


def _cases(pairs):
    for form, (profile, owner, receiver), (old, new) in itertools.product(
        ("using", "typedef"), PROFILES, pairs
    ):
        name = f"Alias_{form}_{profile}_{old}_{new}"
        yield (
            name,
            _pointer(form, name, owner, receiver, SPELLINGS[old]),
            _pointer(form, name, owner, receiver, SPELLINGS[new]),
            (old < 3) != (new < 3),
            profile != "free",
        )


def _member_pairs(reduced, exception_types):
    if not exception_types:
        return [
            (old, 0, new, 0)
            for old, new in itertools.product(range(len(RECEIVERS)), repeat=2)
        ]
    if not reduced:
        states = tuple(itertools.product(range(len(RECEIVERS)), range(len(SPELLINGS))))
        return [
            (*before, *after) for before, after in itertools.product(states, repeat=2)
        ]
    with SCHEDULE.with_name("callable_member_aliases.csv").open(
        encoding="utf-8", newline=""
    ) as table:
        return [tuple(map(int, row)) for row in csv.reader(table)]


def _member_cases(pairs):
    for form, (old_ref, old_spec, new_ref, new_spec) in itertools.product(
        ("using", "typedef"), pairs
    ):
        name = f"Alias_{form}_member_{old_ref}_{old_spec}_{new_ref}_{new_spec}"
        yield (
            name,
            _pointer(form, name, "Owner::", RECEIVERS[old_ref], SPELLINGS[old_spec]),
            _pointer(form, name, "Owner::", RECEIVERS[new_ref], SPELLINGS[new_spec]),
            (old_ref, old_spec < 3) != (new_ref, new_spec < 3),
            True,
        )


def _evaluated_pairs(reduced):
    if reduced:
        with SCHEDULE.with_name("evaluated_callable_aliases.csv").open(
            encoding="utf-8", newline=""
        ) as table:
            return [tuple(map(int, row)) for row in csv.reader(table)]
    states = tuple(itertools.product(range(2), range(3)))
    return [(*before, *after) for before, after in itertools.product(states, repeat=2)]


def _evaluated_declaration(form, name, owner, receiver, value, expression):
    truth = ("false", "true")[value]
    policy = f"Policy_{name}"
    expressions = (
        truth,
        policy,
        f'{policy} && noexcept(Owner{{}}) && sizeof(")") == 2',
    )
    spec = f"noexcept({expressions[expression]})"
    return f"constexpr bool {policy} = {truth};\n" + _pointer(
        form, name, owner, receiver, spec
    )


def _evaluated_cases(pairs):
    for form, (profile, owner, receiver), pair in itertools.product(
        ("using", "typedef"), PROFILES, pairs
    ):
        old, old_form, new, new_form = pair
        name = f"Alias_{form}_{profile}_{old}_{old_form}_{new}_{new_form}"
        yield (
            name,
            _evaluated_declaration(form, name, owner, receiver, old, old_form),
            _evaluated_declaration(form, name, owner, receiver, new, new_form),
            old != new,
            profile != "free",
        )


def _controls(exception_types, evaluated_noexcept=False):
    old_spec = "noexcept(false)" if exception_types else ""
    if evaluated_noexcept:
        old_spec = "noexcept(sizeof(Owner) == 0)"
    for form in ("using", "typedef"):
        for axis, old, new in (
            ("pointer_cv", ("", "", "const", "int"), ("", "", "", "int")),
            (
                "member_cv",
                ("Owner::", "const &", "", "int"),
                ("Owner::", "&", "", "int"),
            ),
            ("receiver_ref", ("Owner::", "&", "", "int"), ("Owner::", "&&", "", "int")),
            ("member_owner", ("Owner::", "&", "", "int"), ("Other::", "&", "", "int")),
            ("argument", ("", "", "", "int"), ("", "", "", "long")),
        ):
            name = f"Control_{form}_{axis}"
            yield (
                name,
                _pointer(form, name, *old[:2], old_spec, outer=old[2], param=old[3]),
                _pointer(form, name, *new[:2], "", outer=new[2], param=new[3]),
                True,
                bool(old[0]),
            )


def _build(root, cc, flag, statements):
    root.mkdir()
    header, library = root / "api.hpp", root / "libaliases.so"
    header.write_text(
        "\n".join(
            [
                '#include "../owners.hpp"',
                *statements,
                f'extern "C" int {SYMBOL}();',
                "",
            ]
        ),
        encoding="utf-8",
    )
    run(
        [
            cc,
            flag,
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        root,
        f'#include "api.hpp"\nint {SYMBOL}() {{ return 0; }}\n',
    )
    exports = run(["nm", "-D", "--defined-only", "--format=posix", library], root)
    if [line.split()[0] for line in exports.stdout.splitlines()] != [SYMBOL]:
        raise ValueError(f"{root}: unexpected ELF exports")
    return library, header


def replay(
    root: Path,
    cc: str,
    edition: str,
    *,
    reduced: bool,
    backend: str = "clang",
    member_combinations: bool = False,
    evaluated_noexcept: bool = False,
) -> dict:
    config = STANDARD_BY_NAME[edition]
    exception_types = config.year >= 2017
    if not (exception_types or member_combinations):
        raise ValueError(
            f"{edition} requires --member-combinations for ref-qualifier coverage"
        )
    if evaluated_noexcept and (not exception_types or member_combinations):
        raise ValueError(
            "evaluated exception types require a standalone C++17+ profile"
        )
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    flag = f"-std={standard}"
    if evaluated_noexcept:
        pairs = _evaluated_pairs(reduced)
        cases = [*_evaluated_cases(pairs), *_controls(exception_types, True)]
        profiles = len(PROFILES) * 2
        reference_pairs = 36
    elif member_combinations:
        pairs = _member_pairs(reduced, exception_types)
        cases = [*_member_cases(pairs), *_controls(exception_types)]
        profiles = 2
        reference_pairs = (
            len(RECEIVERS) * (len(SPELLINGS) if exception_types else 1)
        ) ** 2
    else:
        pairs = _spec_pairs(reduced)
        cases = [*_cases(pairs), *_controls(exception_types)]
        profiles = len(PROFILES) * 2
        reference_pairs = len(SPELLINGS) ** 2
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\nstruct Other {};\n", encoding="utf-8"
    )
    old = _build(root / "old", cc, flag, [before for _, before, _, _, _ in cases])
    new = _build(root / "new", cc, flag, [after for _, _, after, _, _ in cases])
    client = [
        '#include "owners.hpp"',
        'namespace before {\n#include "old/api.hpp"\n}',
        'namespace after {\n#include "new/api.hpp"\n}',
    ]
    client.extend(
        f'static_assert(__is_same(before::{name}, after::{name}) == {str(not changed).lower()}, "{name}");'
        for name, _, _, changed, _ in cases
    )
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "\n".join(client),
    )
    old_snap, new_snap = (inspect(*release, backend, [flag]) for release in (old, new))
    if any(
        not snap.from_headers or snap.ast_producer != backend
        for snap in (old_snap, new_snap)
    ):
        raise ValueError(f"{backend} header evidence unavailable")
    judgement = CHECKER.judge(old_snap, new_snap)
    findings = judgement.findings
    if judgement.verdict == "REFUSED":
        raise ValueError("abicheck refused the comparison")
    check_handle_kinds = backend == "clang" and not evaluated_noexcept
    kinds = ALIAS_FINDINGS if check_handle_kinds else {"TYPEDEF_BASE_CHANGED"}
    by_alias = {name: set() for name, *_ in cases}
    for finding in findings:
        if finding.symbol in by_alias and finding.kind in kinds:
            by_alias[finding.symbol].add(finding.kind)
    rows = []
    for name, _, _, changed, member in cases:
        expected = {"TYPEDEF_BASE_CHANGED"} if changed else set()
        if check_handle_kinds and changed and member:
            expected.add("HANDLE_TYPE_CHANGED")
        rows.append(
            dict(
                alias=name,
                compiler_type_changed=changed,
                expected=sorted(expected),
                found=sorted(by_alias[name]),
            )
        )
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        clang=run(["clang++", "--version"], root).stdout.splitlines()[0],
        member_combinations=member_combinations,
        reference_pairs_per_profile=reference_pairs,
        scheduled_pairs_per_profile=len(pairs),
        profiles=profiles,
        stable_c_export=SYMBOL,
        rows=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--reduced", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--member-combinations", action="store_true")
    modes.add_argument("--evaluated-noexcept", action="store_true")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-callable-") as work:
        report = replay(
            Path(work),
            args.cc,
            args.std,
            reduced=args.reduced,
            backend=args.backend,
            member_combinations=args.member_combinations,
            evaluated_noexcept=args.evaluated_noexcept,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit(
            "Callable alias findings disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
