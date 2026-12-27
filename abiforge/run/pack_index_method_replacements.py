"""Replay pack-selected callback returns across method qualifier changes."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import REFUSED
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, GRAMMAR_HEAD
from abiforge.run.pack_index_array_returns import TABLE
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


class Method(NamedTuple):
    owner: str
    qualifiers: str
    symbol: str


TARGETS = (
    Method("Target", "&", "_ZNR3api6Target5probeEv"),
    Method("Target", "const &&", "_ZNKO3api6Target5probeEv"),
)
CONTROLS = (
    (
        Method("Observer", "volatile &", "_ZNVR3api8Observer5probeEv"),
        Method("Parallel", "const &", "_ZNKR3api8Parallel5probeEv"),
        Method("Parallel", "volatile &", "_ZNVR3api8Parallel5probeEv"),
    ),
    (
        Method("Receiver", "const volatile &&", "_ZNVKO3api8Receiver5probeEv"),
        Method("Parallel", "&&", "_ZNO3api8Parallel5probeEv"),
        Method("Parallel", "const &&", "_ZNKO3api8Parallel5probeEv"),
    ),
)
KINDS = {
    "FUNC_ADDED",
    "FUNC_REMOVED",
    "FUNC_CV_CHANGED",
    "FUNC_REF_QUAL_CHANGED",
    "FUNC_RETURN_CHANGED",
}


class State(NamedTuple):
    index: int
    qualified: int
    spelling: int = 0


def concrete_return(state: State) -> str:
    return f"{('int', 'long')[state.index]} (*(*)[][2])(char)"


def check_consumer(root: Path, cc: str, flag: str, state: State, spelling: str) -> str:
    method = TARGETS[state.qualified]
    argument = ("api::Target &value", "const api::Target &&value")[state.qualified]
    receiver = ("value", "static_cast<const api::Target &&>(value)")[state.qualified]
    client = root / "client.o"
    run(
        [cc, flag, "-pedantic-errors", "-fPIC", "-x", "c++", "-", "-c", "-o", client],
        root,
        f"""#include "api.hpp"
using Expected = {spelling};
Expected import_probe({argument}) {{
    static_assert(__is_same(decltype({receiver}.probe()), Expected));
    return {receiver}.probe();
}}
""",
    )
    imports = run(["nm", "-u", client], root).stdout.splitlines()
    if {line.split()[-1] for line in imports} != {method.symbol}:
        raise ValueError(f"unexpected client imports in {root}: {imports}")
    return method.symbol


def compile_release(
    root: Path, cc: str, flag: str, backend: str, state: State
) -> tuple[AbiSnapshot, set[str], str]:
    root.mkdir()
    header, library = root / "api.hpp", root / "libprobe.so"
    index = (str(state.index), f"0 + {state.index}")[state.spelling]
    target = TARGETS[state.qualified]
    controls = CONTROLS[state.qualified]
    declarations = {
        owner: [] for owner in ("Target", "Observer", "Receiver", "Parallel")
    }
    definitions = ['#include "api.hpp"']
    for method, ret, value in (
        (target, "::types::Grid *", "nullptr"),
        *((control, "int", "0") for control in controls),
    ):
        signature = f"probe() {method.qualifiers} -> {ret}"
        declarations[method.owner].append(f"auto {signature};")
        definitions.append(
            f"auto api::{method.owner}::{signature} {{ return {value}; }}"
        )
    records = "\n".join(
        f"struct {owner} {{ {' '.join(methods)} }};"
        for owner, methods in declarations.items()
    )
    header.write_text(
        f"""#pragma once
namespace types {{
template<unsigned I, class... T> using Pick = T...[I];
using Selected = Pick<{index}, int (*)(char), long (*)(char)>;
using Row = Selected[2];
using Grid = Row[];
}}
namespace api {{
{records}
}}
""",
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
        "\n".join(definitions),
    )
    exports = {
        line.split()[-1]
        for line in run(
            ["nm", "-D", "--defined-only", library], root
        ).stdout.splitlines()
    }
    expected = {target.symbol, *(method.symbol for method in controls)}
    if exports != expected:
        raise ValueError(f"unexpected exports in {library}: {exports}")
    imported = check_consumer(root, cc, flag, state, concrete_return(state))
    snapshot = inspect(
        library, header, backend, [flag], castxml_compiler=cc, clang_compiler=cc
    )
    observed = {
        fn.mangled: fn.resolved_pack_index_return
        for fn in snapshot.declarations.functions
        if fn.resolved_pack_index_return is not None
    }
    if observed != {target.symbol: concrete_return(state)}:
        raise ValueError(
            f"{backend} {state}: unexpected pack-index return evidence {observed}"
        )
    return snapshot, exports, imported


def expected_findings(
    old: State,
    new: State,
    old_exports: set[str],
    new_exports: set[str],
    old_import: str,
) -> set[tuple[str, str]]:
    findings = {("FUNC_REMOVED", symbol) for symbol in old_exports - new_exports}
    findings.update(("FUNC_ADDED", symbol) for symbol in new_exports - old_exports)
    if old_import not in new_exports:
        findings.update(
            (kind, old_import) for kind in ("FUNC_CV_CHANGED", "FUNC_REF_QUAL_CHANGED")
        )
    # The result changes with the index, whether the symbol stays or not.
    if old.index != new.index:
        findings.add(("FUNC_RETURN_CHANGED", old_import))
    return findings


def replay(root: Path, cc: str, backend: str, *, reduced: bool = False) -> dict:
    cc = resolve_driver(cc)
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    states = [State(*parts) for parts in product(range(2), repeat=3)]
    releases = {
        state: compile_release(
            root / "-".join(map(str, state)), cc, flag, backend, state
        )
        for state in states
    }
    with TABLE.open(encoding="utf-8") as table:
        schedule = [
            (State(old_index, old_q), State(new_index, new_q))
            for old_index, old_q, new_index, new_q in (
                map(int, row) for row in csv.reader(table)
            )
        ]
    canonical = set(
        product((state for state in states if not state.spelling), repeat=2)
    )
    if len(schedule) != len(canonical) or set(schedule) != canonical:
        raise ValueError("invalid Lean schedule for ordered replacement states")

    rows = {}
    for old, new in schedule if reduced else product(states, repeat=2):
        before, old_exports, old_import = releases[old]
        after, new_exports, _ = releases[new]
        result = answer(before, after)
        verdict = result["verdict"]
        if verdict == REFUSED:
            raise ValueError(f"{backend} {old} → {new}: checker refused the comparison")
        observed = {pair for pair in result["findings"] if pair[0] in KINDS}
        expected = expected_findings(old, new, old_exports, new_exports, old_import)
        if observed != expected:
            raise ValueError(
                f"{backend} {old} → {new}: expected {sorted(expected)}, got {sorted(observed)}"
            )
        rows[old, new] = {
            "old_symbol": old_import,
            "new_symbol": TARGETS[new.qualified].symbol,
            "old_return": concrete_return(old),
            "new_return": concrete_return(new),
            "old_import_resolves": old_import in new_exports,
            "findings": sorted(observed),
            "verdict": verdict,
        }
    for (old, new), row in rows.items():
        if row != rows[old._replace(spelling=0), new._replace(spelling=0)]:
            raise ValueError("the compact schedule changes the replacement observation")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in schedule],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="abiforge-pack-index-method-replacements-"
    ) as tmp:
        receipt = replay(Path(tmp), args.cc, args.backend, reduced=args.reduced)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
