"""Replay C++26 pack selection inside parameter and result slots of callable aliases."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, GRAMMAR_HEAD
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

SCHEDULE = Path(__file__).resolve().parents[2] / "formal/fixtures/pack_indexing.csv"
OWNERS = "#pragma once\nstruct Owner {};\nstruct ItemA {};\nstruct ItemB {};\n"
COMMON = (
    "template<unsigned Index, class... Types> using Pick = Types...[Index];",
    "using Neighbor = short (*)(float);",
)


class State(NamedTuple):
    index: int
    additive: int
    named: int


class Profile(NamedTuple):
    name: str
    signature: str
    types: tuple[str, str]


PROFILES = (
    Profile("FreeParameter", "void (*)(Neighbor, {slot})", ("int &", "long const &")),
    Profile("FreeResult", "auto (*)(Neighbor) -> {slot}", ("int", "long")),
    Profile(
        "MemberParameter",
        "void (Owner::*)(Neighbor, {slot}) const &",
        ("int (*)(char)", "long (*)(char)"),
    ),
    Profile(
        "MemberResult",
        "auto (Owner::*)(Neighbor) && noexcept -> {slot}",
        ("ItemA *", "ItemB const *"),
    ),
)


def declarations(
    profile: Profile, name: str, state: State, *, repeated: bool = False
) -> tuple[str, ...]:
    index = f"0 + {state.index}" if state.additive else str(state.index)
    elements = profile.types[:1] * 2 if repeated else profile.types
    selected = f"Pick<Index_{name}, {', '.join(elements)}>"
    slot = f"Selected_{name}" if state.named else selected
    exact = profile.signature.format(slot=elements[state.index])
    return (
        f"enum : unsigned {{ Index_{name} = {index} }};",
        f"using Selected_{name} = {selected};",
        f"using {name} = {profile.signature.format(slot=slot)};",
        f'static_assert(__is_same({name}, {exact}), "{name} has its selected type");',
    )


def replay(root: Path, cc: str, backend: str, *, reduced: bool = False) -> dict:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    with SCHEDULE.open(encoding="utf-8") as table:
        keys = [tuple(map(int, row)) for row in csv.reader(table)]
    if reduced:
        cases = [
            (profile, State(old, 0, 0), State(new, 0, 0)) for profile, old, new in keys
        ]
    else:
        states = tuple(State(*bits) for bits in product(range(2), repeat=3))
        cases = list(product(range(len(PROFILES)), states, states))

    (root / "owners.hpp").write_text(OWNERS, encoding="utf-8")
    before, after = list(COMMON), list(COMMON)
    expected = {}
    rows = []
    for index, (profile_id, old, new) in enumerate(cases):
        profile = PROFILES[profile_id]
        name = f"Alias{index}"
        before.extend(declarations(profile, name, old))
        after.extend(declarations(profile, name, new))
        expected[name] = old.index != new.index
        rows.append(
            {
                "alias": name,
                "profile": profile.name,
                "old": old,
                "new": new,
                "old_type": profile.types[old.index],
                "new_type": profile.types[new.index],
                "expected": expected[name],
            }
        )

    for profile in PROFILES:
        name = f"Repeated{profile.name}"
        before.extend(declarations(profile, name, State(0, 0, 0), repeated=True))
        after.extend(declarations(profile, name, State(1, 1, 1), repeated=True))
        expected[name] = False

    found = check_alias_replay(
        root, cc, flag, backend, before, after, expected, castxml_compiler=cc
    )
    for row in rows:
        row["found"] = row["alias"] in found
    return {
        "edition": EDITION,
        "grammar": GRAMMAR_HEAD,
        "backend": backend,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "reference_scenarios": len(PROFILES) * 64,
        "compact_scenarios": len(keys),
        "rows": rows,
        "changed_controls": sorted(
            name for name in found if name.startswith("Repeated")
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-callable-pack-index-") as tmp:
        report = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if report["changed_controls"] or any(
        row["found"] != row["expected"] for row in report["rows"]
    ):
        raise SystemExit(
            "Callable pack selections disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
