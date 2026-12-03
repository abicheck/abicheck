"""Check composed C++ declarators in callable pointer parameters and returns."""

from __future__ import annotations

import argparse
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS
from abiforge.run.callable_sibling_indirections import State, callable_state_pairs
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver


class Profile(NamedTuple):
    name: str
    slots: tuple[str, str]
    wraps_callback: bool = False
    distinct: bool = True


PROFILES = (
    Profile("pointer_inner_cv", ("const int **", "int *const *")),
    Profile("pointer_depth", ("int **", "int ***")),
    Profile("array_ref_bound", ("const int (&)[3]", "const int (&)[4]")),
    Profile("array_dimensions", ("int (&)[2][3]", "int (&)[3][2]")),
    Profile("array_element_cv", ("int *(&)[2]", "int *const (&)[2]")),
    Profile("array_pointer", ("int (*)[3]", "int (*)[4]")),
    Profile("callback_ref_category", ("&", "&&"), wraps_callback=True),
    Profile("callback_ref_cv", ("&", "const &"), wraps_callback=True),
    Profile("decayed_extent", ("int[3]", "int[4]"), distinct=False),
)


def _declarations(
    name: str,
    profile: Profile,
    returns_slot: bool,
    member: bool,
    exception_types: bool,
    state: State,
) -> tuple[str, str, str]:
    slot_name = f"Slot_{name}"
    callback_name = f"Callback_{name}"
    pointer, receiver = ("Owner::*", " const &") if member else ("*", "")
    parameter = "char" if exception_types else ("char", "long")[state.callback]
    inner_exception = " noexcept" if exception_types and state.callback else ""
    outer_exception = " noexcept" if exception_types else ""
    slot_type = profile.slots[state.sibling]
    if profile.wraps_callback:
        slot_type = (
            f"int ({pointer}{slot_type})({parameter}){receiver}{inner_exception}"
        )
        sibling = "short"
    else:
        sibling = callback_name
    callback_type = f"int ({pointer})({parameter}){receiver}{inner_exception}"
    slot = slot_name if state.named else slot_type
    target = (
        f"auto ({pointer})({sibling}){receiver}{outer_exception} -> {slot}"
        if returns_slot
        else f"void ({pointer})({sibling}, {slot}){receiver}{outer_exception}"
    )
    return (
        f"using {slot_name} = {slot_type};",
        f"using {callback_name} = {callback_type};",
        f"using {name} = {target};",
    )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if standard is None:
        raise ValueError(f"{cc} does not support {edition}")
    flag = f"-std={standard}"
    exception_types = config.year >= 2017
    rows = []
    before: list[str] = []
    after: list[str] = []
    expected: dict[str, bool] = {}
    sizes: dict[str, int] = {}
    for profile in PROFILES:
        pairs = callable_state_pairs(reduced, distinct=profile.distinct)
        sizes[profile.name] = len(pairs)
        placements = (False, True) if profile.distinct else (False,)
        for returns_slot, member, (index, (old, new)) in product(
            placements, (False, True), enumerate(pairs)
        ):
            name = f"Alias_{profile.name}_{int(returns_slot)}_{int(member)}_{index}"
            before.extend(
                _declarations(name, profile, returns_slot, member, exception_types, old)
            )
            after.extend(
                _declarations(name, profile, returns_slot, member, exception_types, new)
            )
            expected[name] = old.callback != new.callback or (
                profile.distinct and old.sibling != new.sibling
            )
            rows.append(
                dict(
                    alias=name,
                    profile=profile.name,
                    old=old,
                    new=new,
                    expected=expected[name],
                )
            )
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    changed = check_alias_replay(root, cc, flag, backend, before, after, expected)
    for row in rows:
        row["found"] = row["alias"] in changed
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=64,
        scheduled_pairs_per_profile=sizes,
        rows=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS, default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="abiforge-callable-declarators-"
    ) as directory:
        result = replay(
            Path(directory), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if any(row["expected"] != row["found"] for row in result["rows"]):
        raise SystemExit("abicheck disagreed with the compiler type oracle")


if __name__ == "__main__":
    main()
