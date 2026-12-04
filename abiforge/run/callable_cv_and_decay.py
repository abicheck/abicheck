"""Replay concrete cv removal and array or function decay in callable aliases."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Iterator
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_deduced_types import (
    State,
    callable_with_slot,
    type_spelling_pairs,
)
from abiforge.run.callable_specializations_and_vectorcall import Case
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver


class Profile(NamedTuple):
    name: str
    transform: str
    operand_types: tuple[str, str]
    result_types: tuple[str, str]
    pointer_to_result: bool = False
    intrinsic_template: bool = False

    @property
    def distinct(self) -> bool:
        return self.result_types[0] != self.result_types[1]


PROFILES = (
    Profile(
        "cv_pointee",
        "remove_cv",
        ("int const * volatile", "int * const"),
        ("int const *", "int *"),
    ),
    Profile(
        "cvref_array",
        "remove_cvref",
        ("int const (&)[2]", "int volatile (&&)[3]"),
        ("int[2]", "int[3]"),
        pointer_to_result=True,
    ),
    Profile(
        "cvref_scalar",
        "remove_cvref",
        ("int const &", "int volatile &&"),
        ("int", "int"),
    ),
    Profile(
        "decay_inner_extent",
        "decay",
        ("int const[2][3]", "int const[4][5]"),
        ("int const (*)[3]", "int const (*)[5]"),
    ),
    Profile(
        "decay_outer_extent",
        "decay",
        ("int const[2][3]", "int const[4][3]"),
        ("int const (*)[3]", "int const (*)[3]"),
    ),
    Profile(
        "decay_function",
        "decay",
        ("int(char)", "int(long)"),
        ("int (*)(char)", "int (*)(long)"),
    ),
)


def _operands(profiles: tuple[Profile, ...]) -> tuple[list[str], list[str]]:
    before: list[str] = []
    after: list[str] = []
    for profile, old, new in product(profiles, (0, 1), (0, 1)):
        name = f"Operand_{profile.name}_{old}_{new}"
        before.append(f"using {name} = {profile.operand_types[old]};")
        after.append(f"using {name} = {profile.operand_types[new]};")
    return before, after


def _declarations(
    name: str,
    operand: str,
    profile: Profile,
    returns_operand: bool,
    member: bool,
    year: int,
    state: State,
) -> tuple[str, ...]:
    trait = f"typename std::{profile.transform}<{operand}>::type"
    if profile.transform == "remove_cvref" and year < 2020:
        trait = f"typename std::remove_cv<typename std::remove_reference<{operand}>::type>::type"
    intrinsic = (
        f"AbiForge_{profile.transform}<{operand}>"
        if profile.intrinsic_template
        else f"__{profile.transform}({operand})"
    )
    result = (profile.result_types[state.operand], intrinsic, trait)[state.spelling]
    prefix: tuple[str, ...] = ()
    if profile.pointer_to_result:
        prefix = (f"using Result_{name} = {result};",)
        result = f"Result_{name} *"
    return prefix + callable_with_slot(
        name, result, returns_operand, member, year >= 2017, state.callback
    )


def _cases(
    profiles: tuple[Profile, ...], year: int, *, reduced: bool
) -> Iterator[Case]:
    for profile, returns_operand, member in product(
        profiles, (False, True), (False, True)
    ):
        pairs = type_spelling_pairs(
            reduced, representative=1, distinct=profile.distinct
        )
        for index, (old, new) in enumerate(pairs):
            name = f"Alias_{profile.name}_{int(returns_operand)}_{int(member)}_{index}"
            operand = f"Operand_{profile.name}_{old.operand}_{new.operand}"
            yield Case(
                name,
                profile.name,
                _declarations(
                    name, operand, profile, returns_operand, member, year, old
                ),
                _declarations(
                    name, operand, profile, returns_operand, member, year, new
                ),
                old.callback != new.callback
                or (profile.distinct and old.operand != new.operand),
            )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    return replay_profiles(PROFILES, root, cc, edition, backend, reduced=reduced)


def replay_profiles(
    profiles: tuple[Profile, ...],
    root: Path,
    cc: str,
    edition: str,
    backend: str,
    *,
    reduced: bool,
    extra_declarations: tuple[str, ...] = (),
) -> dict:
    compiler = run([cc, "--version"], root).stdout.splitlines()[0]
    target = run([cc, "-dumpmachine"], root).stdout.strip()
    if (
        "clang" not in compiler.lower()
        or "linux" not in target
        or not target.startswith("x86_64-")
    ):
        raise ValueError(
            f"callable transform replay requires Clang targeting x86-64 Linux, got {compiler} ({target})"
        )
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    # Declare builtin aliases before the standard library header can reuse their names.
    transforms = sorted(
        {profile.transform for profile in profiles if profile.intrinsic_template}
    )
    intrinsic_aliases = [
        f"template<class T> using AbiForge_{kind} = __{kind}(T);" for kind in transforms
    ]
    (root / "owners.hpp").write_text(
        "\n".join(
            (
                "#pragma once",
                *intrinsic_aliases,
                "#include <type_traits>",
                "struct Owner {};",
                *extra_declarations,
                "",
            )
        ),
        encoding="utf-8",
    )
    cases = list(_cases(profiles, config.year, reduced=reduced))
    before, after = _operands(profiles)
    found = check_alias_replay(
        root,
        cc,
        f"-std={standard}",
        backend,
        before + [line for case in cases for line in case.before],
        after + [line for case in cases for line in case.after],
        {case.name: case.changed for case in cases},
    )
    return dict(
        edition=edition,
        backend=backend,
        compiler=compiler,
        rows=[
            dict(
                alias=case.name,
                profile=case.profile,
                expected=case.changed,
                found=case.name in found,
            )
            for case in cases
        ],
    )


def main(
    profiles: tuple[Profile, ...] = PROFILES,
    *,
    description: str | None = __doc__,
    extra_declarations: tuple[str, ...] = (),
) -> None:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-cv-decay-") as directory:
        report = replay_profiles(
            profiles,
            Path(directory),
            args.cc,
            args.std,
            args.backend,
            reduced=args.reduced,
            extra_declarations=extra_declarations,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in report["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
