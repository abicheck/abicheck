"""Replay independent pack-selected returns on two C++ overloads."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from enum import StrEnum
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, GRAMMAR_HEAD
from abiforge.run.pack_index_array_returns import TABLE
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


class Overload(NamedTuple):
    declarator: str
    symbol: str
    client_parameter: str
    call: str


class OverloadSet(NamedTuple):
    owner: str
    overloads: tuple[Overload, Overload, Overload]
    namespace: str = "api"


class Lookup(StrEnum):
    ANCHORED = "anchored"
    RELATIVE = "relative"
    NAMESPACE = "namespace"
    BASE_USING = "base-using"


FREE = OverloadSet(
    "",
    (
        Overload("probe(short)", "_ZN3api5probeEs", "short value", "api::probe(value)"),
        Overload("probe(long)", "_ZN3api5probeEl", "long value", "api::probe(value)"),
        Overload("probe(char)", "_ZN3api5probeEc", "char value", "api::probe(value)"),
    ),
)
NESTED_FREE = OverloadSet(
    "",
    (
        Overload(
            "probe(short)",
            "_ZN3api5inner5probeEs",
            "short value",
            "api::inner::probe(value)",
        ),
        Overload(
            "probe(long)",
            "_ZN3api5inner5probeEl",
            "long value",
            "api::inner::probe(value)",
        ),
        Overload(
            "probe(char)",
            "_ZN3api5inner5probeEc",
            "char value",
            "api::inner::probe(value)",
        ),
    ),
    namespace="api::inner",
)
MEMBERS = OverloadSet(
    "Owner",
    (
        Overload(
            "probe() const &",
            "_ZNKR3api5Owner5probeEv",
            "const api::Owner &value",
            "value.probe()",
        ),
        Overload(
            "probe() &&",
            "_ZNO3api5Owner5probeEv",
            "api::Owner &&value",
            "static_cast<api::Owner &&>(value).probe()",
        ),
        Overload(
            "probe() &", "_ZNR3api5Owner5probeEv", "api::Owner &value", "value.probe()"
        ),
    ),
)


class State(NamedTuple):
    short_index: int
    long_index: int
    spelling: int = 0


def expected_returns(state: State, fixture: OverloadSet = FREE) -> dict[str, str]:
    return {
        overload.symbol: f"{('int', 'long')[index]} (*(*)[][2])(char)"
        for overload, index in zip(fixture.overloads[:2], state[:2], strict=True)
    }


def check_client_types(
    root: Path, cc: str, flag: str, returns: dict[str, str], fixture: OverloadSet = FREE
) -> None:
    checks = ['#include "api.hpp"']
    types = {**returns, fixture.overloads[-1].symbol: "int *"}
    for index, overload in enumerate(fixture.overloads):
        checks.append(f"using Expected_{index} = {types[overload.symbol]};")
        checks.append(
            f"Expected_{index} import_{index}({overload.client_parameter}) {{\n"
            f"    static_assert(__is_same(decltype({overload.call}), Expected_{index}));\n"
            f"    return {overload.call};\n"
            "}"
        )
    client = root / "client.o"
    run(
        [cc, flag, "-pedantic-errors", "-x", "c++", "-", "-c", "-o", client],
        root,
        "\n".join(checks),
    )
    imports = run(["nm", "-u", client], root).stdout
    if {line.split()[-1] for line in imports.splitlines()} != {
        overload.symbol for overload in fixture.overloads
    }:
        raise ValueError(f"unexpected client imports in {root}")


def compile_release(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    state: State,
    fixture: OverloadSet = FREE,
    *,
    lookup: Lookup = Lookup.ANCHORED,
) -> AbiSnapshot:
    root.mkdir()
    header, library = root / "api.hpp", root / "libprobe.so"
    short, long = (f"0 + {i}" if state.spelling else str(i) for i in state[:2])
    types = ("::types::ShortGrid *", "::types::LongGrid *", "types::ShortGrid *")
    if lookup != Lookup.ANCHORED:
        types = ("types::ShortGrid *", "LongGrid *", "types::Keep *")
    if lookup == Lookup.BASE_USING:
        types = ("ShortGrid *", "LongGrid *", "Keep *")
    declarations = [
        f"auto {overload.declarator} -> {target};"
        for overload, target in zip(fixture.overloads, types, strict=True)
    ]
    aliases = f"""template<unsigned I, class... T> using Pick = T...[I];
using Short = Pick<{short}, int (*)(char), long (*)(char)>;
using Long = Pick<{long}, int (*)(char), long (*)(char)>;
using ShortRow = Short[2];
using LongRow = Long[2];
using ShortGrid = ShortRow[];
using LongGrid = LongRow[];
"""
    scope_keyword = "struct" if fixture.owner else "namespace"
    scope_end = "};" if fixture.owner else "}"
    bases = ""
    if lookup == Lookup.RELATIVE:
        global_types = "namespace types { using Keep = int; }"
        local_api = [
            declarations[-1],
            f"{scope_keyword} types {{\n{aliases}using Keep = ShortGrid;\n{scope_end}",
            "using LongGrid = types::LongGrid;",
            *declarations[:2],
        ]
        # The out-of-line control definition occurs after the nested types.
        # Preserve the type selected at the earlier declaration.
        definition_types = (*types[:2], "::types::Keep *")
    elif lookup == Lookup.NAMESPACE:
        global_types = (
            f"namespace api::types {{\n{aliases}using Keep = ShortGrid;\n}}\n"
            "namespace controls { using Keep = int; }"
        )
        local_api = [
            "using ::api::types::LongGrid;",
            *declarations[:2],
            "namespace types = controls;",
            declarations[-1],
        ]
        # The first return binds outside api::inner. Its definition must continue
        # to use that type after the namespace alias shadows the outer name.
        definition_types = ("::api::types::ShortGrid *", types[1], "::controls::Keep *")
    elif lookup == Lookup.BASE_USING:
        global_types = f"""namespace types {{
{aliases}
}}
namespace api {{
struct First {{
    using ShortGrid = ::types::ShortGrid;
    using LongGrid = short;
    using Keep = ShortGrid;
}};
struct Second {{
    using ShortGrid = short;
    using LongGrid = ::types::LongGrid;
    using Keep = int;
}};
}}
"""
        bases = " : First, Second"
        local_api = [
            "using First::ShortGrid;",
            "using Second::LongGrid;",
            "using Second::Keep;",
            *declarations,
        ]
        definition_types = types
    else:
        global_types = f"namespace types {{\n{aliases}}}"
        local_api = [
            f"{scope_keyword} types {{ using ShortGrid = int; {scope_end}",
            *declarations,
        ]
        definition_types = types
    qualifier = f"{fixture.namespace}::"
    if fixture.owner:
        qualifier += f"{fixture.owner}::"
    if fixture.owner:
        local_api = [f"struct {fixture.owner}{bases} {{", *local_api, "};"]
    header.write_text(
        "\n".join(
            [
                "#pragma once",
                global_types,
                f"namespace {fixture.namespace} {{",
                *local_api,
                "}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    source = "\n".join(
        ['#include "api.hpp"']
        + [
            f"auto {qualifier}{overload.declarator} -> {target} {{ return nullptr; }}"
            for overload, target in zip(
                fixture.overloads, definition_types, strict=True
            )
        ]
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
        source,
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != {
        overload.symbol for overload in fixture.overloads
    }:
        raise ValueError(f"unexpected exports in {library}")
    check_client_types(root, cc, flag, expected_returns(state, fixture), fixture)
    return inspect(library, header, backend, [flag], castxml_compiler=cc)


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool = False,
    fixture: OverloadSet = FREE,
    lookup: Lookup = Lookup.ANCHORED,
) -> dict:
    if (lookup == Lookup.NAMESPACE) != (fixture == NESTED_FREE):
        raise ValueError("namespace lookup requires the nested free-function fixture")
    if lookup == Lookup.BASE_USING and fixture != MEMBERS:
        raise ValueError("base using-declarations require the member fixture")
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    states = [State(*parts) for parts in product(range(2), repeat=3)]
    flag = f"-std={standard}"
    releases = {
        state: compile_release(
            root / "-".join(map(str, state)),
            cc,
            flag,
            backend,
            state,
            fixture,
            lookup=lookup,
        )
        for state in states
    }
    observations = {}
    symbols = {overload.symbol for overload in fixture.overloads}
    for state, snapshot in releases.items():
        observed = {
            fn.mangled: fn.resolved_pack_index_return
            for fn in snapshot.declarations.functions
            if fn.mangled in symbols and fn.resolved_pack_index_return is not None
        }
        if observed != expected_returns(state, fixture):
            raise ValueError(
                f"{backend} {state}: unexpected return evidence {observed}"
            )
        observations[state] = observed

    def compare(old: State, new: State) -> dict:
        before, after = observations[old], observations[new]
        findings = answer(releases[old], releases[new])["findings"]
        changed = sorted(
            symbol for kind, symbol in findings if kind == "FUNC_RETURN_CHANGED"
        )
        expected = sorted(
            symbol for symbol in before if before[symbol] != after[symbol]
        )
        if changed != expected:
            raise ValueError(
                f"{backend} {old} → {new}: expected {expected}, got {changed}"
            )
        return {"old": before, "new": after, "findings": changed}

    with TABLE.open(encoding="utf-8") as table:
        keys = [tuple(map(int, row)) for row in csv.reader(table)]
    canonical = [
        (State(old_short, old_long), State(new_short, new_long))
        for old_short, old_long, new_short, new_long in keys
    ]
    states_without_spelling = [state for state in states if not state.spelling]
    if len(canonical) != len(set(canonical)) or set(canonical) != set(
        product(states_without_spelling, repeat=2)
    ):
        raise ValueError("invalid Lean schedule for ordered overload states")
    pairs = canonical if reduced else product(states, repeat=2)
    rows = {(old, new): compare(old, new) for old, new in pairs}
    for (old, new), row in rows.items():
        if row != rows[old._replace(spelling=0), new._replace(spelling=0)]:
            raise ValueError("the compact schedule changes overload attribution")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "scope": "member" if fixture.owner else "free",
        "lookup": lookup.value,
        "reference_scenarios": len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in canonical],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--members", action="store_true")
    lookup = parser.add_mutually_exclusive_group()
    lookup.add_argument(
        "--relative", dest="lookup", action="store_const", const=Lookup.RELATIVE
    )
    lookup.add_argument(
        "--namespace-lookup",
        dest="lookup",
        action="store_const",
        const=Lookup.NAMESPACE,
    )
    lookup.add_argument(
        "--base-using", dest="lookup", action="store_const", const=Lookup.BASE_USING
    )
    parser.set_defaults(lookup=Lookup.ANCHORED)
    args = parser.parse_args()
    if args.members and args.lookup == Lookup.NAMESPACE:
        parser.error("--namespace-lookup is available for free functions")
    with tempfile.TemporaryDirectory(
        prefix="abiforge-pack-index-overload-returns-"
    ) as tmp:
        fixture = MEMBERS if args.members or args.lookup == Lookup.BASE_USING else FREE
        if args.lookup == Lookup.NAMESPACE:
            fixture = NESTED_FREE
        receipt = replay(
            Path(tmp),
            args.cc,
            args.backend,
            reduced=args.reduced,
            fixture=fixture,
            lookup=args.lookup,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
