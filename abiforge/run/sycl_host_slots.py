# SPDX-License-Identifier: Apache-2.0
"""Judge every SYCL host-interface cell against compilers.

``python -m abiforge.run.sycl_host_slots OUT [--family NAME,...] [--jobs N]
[--compiler g++] [--backend castxml|clang] [--sdk icpx] [--write]``

Each family of ``model.sycl_space`` becomes one old and one new library, and
each cell one namespace in both. Three answers are read per cell:

1. **the compiler's**: whether the two types are one type, whether a client's
   argument still converts, each type's size, alignment, tail padding and way of
   return, and the exported symbols;
2. **the checker's**: the findings on that namespace;
3. **the Lean model's** (:func:`expected`): the least a client meets.

The compiler must agree with the model, and the checker with the model.

This runs with any host C++ compiler against the declarations in
``fixtures/sycl_decls``. ``--sdk`` (:func:`compare_declarations`) builds the same
libraries with a SYCL compiler and requires equal symbols and type facts, which
is what lets the portable answer stand for the SDK's.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from abiforge.model.finding import _RANK, Finding
from abiforge.model.sycl_predictions import State, predictions
from abiforge.model.sycl_space import FAMILIES, INCLUDES, Cell, cells, header, source

DECLARATIONS = Path(__file__).resolve().parents[1] / "fixtures" / "sycl_decls"
RECEIPT = Path(__file__).resolve().parents[1] / "receipts/sycl_surface/coverage.json"
_STANDARD = "-std=c++17"
#: Cells in one library pair. A header parse grows faster than its cell count.
_SHARD = 250
#: The same for a family that includes standard headers. They are larger than its
#: cells, so fewer and larger pairs cost less.
_SHARD_WITH_STANDARD_HEADERS = 750
_CELL = re.compile(r"[a-z_]+_\d+to\d+_cell")


@dataclass(frozen=True)
class Shape:
    """What the compiler says about one type."""

    size: int
    align: int
    #: The offset of an ``int`` after the type as a base, or 0 for a non-class.
    tail: int
    registers: bool


@dataclass(frozen=True)
class Observation:
    """What the compiler says about one cell."""

    same_type: bool
    old: Shape
    new: Shape
    symbols_kept: bool
    #: A new pointer initializes an old one without a cast.
    converts: bool


def _worst(findings: Iterable[Finding]) -> str:
    impacts = (f.impact or "NO_CHANGE" for f in findings)
    return max(impacts, key=_RANK.__getitem__, default="NO_CHANGE")


@dataclass(frozen=True)
class Expectation:
    """The verdict range and the kinds, one of which must name the cell."""

    minimum: str
    maximum: str
    kinds: frozenset[str]

    def problem(self, findings: Iterable[Finding]) -> str | None:
        found = list(findings)
        impact = _worst(found)
        kinds = {f.kind for f in found}
        if not _RANK[self.minimum] <= _RANK[impact] <= _RANK[self.maximum]:
            return f"{impact} {sorted(kinds)}, want {self.minimum}..{self.maximum}"
        if self.kinds and not any(
            f.kind in self.kinds
            and _RANK[f.impact or "NO_CHANGE"] >= _RANK[self.minimum]
            for f in found
        ):
            return f"{sorted(kinds)}: none of {sorted(self.kinds)} is {self.minimum}"
        return None


_SIGNATURE = frozenset({"FUNC_PARAMS_CHANGED", "FUNC_REMOVED"})
#: CastXML gives a constructor no linker name, so its lost export has a kind of
#: its own there.
_CONSTRUCTOR = _SIGNATURE | {"FUNC_REMOVED_ELF_ONLY"}
_RECORD = frozenset(
    {
        "TYPE_FIELD_TYPE_CHANGED",
        "STRUCT_FIELD_TYPE_CHANGED",
        "TYPE_BASE_CHANGED",
        "TYPE_SIZE_CHANGED",
    }
)


_RESULT = frozenset(
    {
        "ABI_EQUIVALENT_TYPE_CHANGED",
        "FUNC_RETURN_CHANGED",
        "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED",
        "FUNC_RETURN_POINTEE_QUALIFIER_ADDED",
        "FUNC_RETURN_POINTEE_QUALIFIER_CHANGED",
    }
)
_FIELD = _RECORD | {"ABI_EQUIVALENT_TYPE_CHANGED", "FIELD_POINTEE_QUALIFIER_CHANGED"}
_VARIABLE = frozenset({"VAR_TYPE_CHANGED"})

#: A finding that names the cell, by position. Any other position's slot is part
#: of a mangled name.
_KINDS = {
    "result": _RESULT,
    "reference_result": _RESULT,
    "pointer_result": _RESULT,
    "constructor": _CONSTRUCTOR,
    "field": _FIELD,
    "array_field": _FIELD,
    "bitfield_neighbour": _FIELD,
    "pointer_field": _FIELD,
    "base": _RECORD,
    "variable": _VARIABLE,
    "static_member": _VARIABLE,
    # The primary template stays declared, and only its export is lost.
    "template_instance": _SIGNATURE | {"INSTANTIATION_MISSING_FROM_BINARY"},
    "alias": frozenset({"TYPEDEF_BASE_CHANGED"}),
    "inline_function": frozenset(
        {"HEADER_ONLY_FUNCTION_PARAMS_CHANGED", "INLINE_FUNCTION_REMOVED"}
    ),
}
#: The positions among them whose slot is part of a mangled name all the same.
_ENCODED = frozenset({"constructor", "template_instance"})


#: The other positions with an exported name. It takes the type's ABI tag.
_NAMED = frozenset(
    {"result", "reference_result", "pointer_result", "variable", "static_member"}
)


def name_kept(cell: Cell) -> bool:
    """The model keeps the exported name of a slot that no name encodes."""
    old, new = predictions().pair(cell)
    return cell.position not in _NAMED or old.tag == new.tag


def expected(cell: Cell) -> Expectation:
    """What a correct report says, from the Lean model alone.

    The model gives the least a client meets, and a report below it hides a break.
    A stricter report is counted (:attr:`Report.stricter`). Those are slots that no
    mangled name encodes and that change to a type of the same layout: the model
    has a source break, and the checker reports ``BREAKING`` because an old client
    reads the bytes as another type.
    A header-only function never breaks a binary, so nothing stricter is right.
    """
    floor = predictions().impact(cell)
    if floor == "NO_CHANGE":
        return Expectation(floor, floor, frozenset())
    if not name_kept(cell):
        # An ABI tag comes or goes: the old name is gone, whatever it named.
        return Expectation(floor, floor, _SIGNATURE | {"VAR_REMOVED"})
    ceiling = floor if cell.position == "inline_function" else "BREAKING"
    return Expectation(floor, ceiling, _KINDS.get(cell.position, _SIGNATURE))


#: True statements about the SDK's types that a cell brings into the interface or
#: takes out of it. Each is a risk, not a claimed break: a layout that a side's
#: headers only name, a type's reachability, a standard type passed by value.
_ADVISORIES = frozenset(
    {
        "LAYOUT_UNVERIFIABLE",
        "PUBLIC_API_EXPOSES_STL_BY_VALUE",
        "PUBLIC_REACHABILITY_CHANGED",
    }
)


def _run(command: list[str], env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=600, env=env
    )
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:4])}: {done.stderr[-3000:]}")
    return done.stdout


_PROBE = """#include "api.h"
#include <cstddef>
#include <cstdio>
#include <type_traits>
template <class T, bool = std::is_class<T>::value> struct Derived : T { int tail; };
template <class T> struct Derived<T, false> {};
template <class T> std::size_t tail(std::true_type) { return offsetof(Derived<T>, tail); }
template <class T> std::size_t tail(std::false_type) { return 0; }
template <class T> void shape() {
    std::printf(" %zu %zu %zu %d", sizeof(T), alignof(T), tail<T>(std::is_class<T>()),
                std::is_trivially_copy_constructible<T>::value &&
                    std::is_trivially_destructible<T>::value);
}
template <class Old, class New> void probe(const char *cell) {
    std::printf("%s", cell);
    shape<Old>();
    shape<New>();
    std::printf(" %d %d\\n", std::is_same<Old, New>::value,
                std::is_pointer<Old>::value && std::is_pointer<New>::value &&
                    std::is_convertible<New, Old>::value);
}
int main() {
"""


def _runtime_env(compiler: str) -> dict[str, str]:
    """The environment in which a program that *compiler* links finds
    ``libsycl.so``. Another compiler prints the bare name: nothing to add."""
    library = Path(_run([compiler, "-print-file-name=libsycl.so"]).strip())
    if not library.is_absolute():
        return dict(os.environ)
    paths = [str(library.resolve().parent), os.environ.get("LD_LIBRARY_PATH", "")]
    return {**os.environ, "LD_LIBRARY_PATH": os.pathsep.join(filter(None, paths))}


def observe(
    chosen: list[Cell], directory: Path, compiler: list[str]
) -> dict[str, Observation]:
    """The compiler's facts about each cell; *directory* holds both builds."""
    # A reference has no layout, so a transport edit is probed by its type alone.
    program = _PROBE + "".join(
        f'probe<{cell.old}, {cell.new}>("{cell.name}");\n' for cell in chosen
    )
    probe = directory / "probe.cpp"
    probe.write_text(program + "}\n")
    _run(
        [
            *compiler,
            "-I",
            str(directory / "old"),
            str(probe),
            "-o",
            str(directory / "probe"),
        ]
    )
    old, new = (exports(directory / side / "lib.so") for side in ("old", "new"))
    facts = {}
    for line in _run(
        [str(directory / "probe")], _runtime_env(compiler[0])
    ).splitlines():
        name, *shapes, same_type, converts = line.split()
        before, after = (
            Shape(int(s), int(a), int(t), r == "1")
            for s, a, t, r in (shapes[:4], shapes[4:])
        )
        facts[name] = Observation(
            same_type == "1",
            before,
            after,
            old.get(name) == new.get(name),
            converts == "1",
        )
    return facts


def _shape(state: State) -> Shape:
    """The model's answer in the probe's terms: an ``int`` follows the base."""
    tail = -(-state.data_size // 4) * 4 if state.is_class else 0
    return Shape(state.size, state.align, tail, state.registers)


def model_problem(cell: Cell, seen: Observation) -> str | None:
    """Where the compiler contradicts the Lean model."""
    model = predictions()
    old, new = model.pair(cell)
    kept = cell.position in _KINDS and cell.position not in _ENCODED and name_kept(cell)
    claims = Observation(
        old.canonical == new.canonical,
        _shape(old),
        _shape(new),
        kept or model.same_type(cell),
        any(cell.transports) and seen.converts or model.converts(cell),
    )
    return None if claims == seen else f"model {claims}, compiler {seen}"


def exports(library: Path) -> dict[str, frozenset[str]]:
    """Each cell's exported symbols."""
    found: dict[str, set[str]] = {}
    for line in _run(["nm", "-D", "--defined-only", str(library)]).splitlines():
        symbol = line.split()[-1]
        if match := _CELL.search(symbol):
            found.setdefault(match[0], set()).add(symbol)
    return {name: frozenset(symbols) for name, symbols in found.items()}


def build(chosen: list[Cell], directory: Path, compiler: list[str]) -> None:
    for side, name in enumerate(("old", "new")):
        tree = directory / name
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "api.h").write_text(header(chosen, side))
        (tree / "lib.cpp").write_text(source(chosen, side))
        _run(
            [
                *compiler,
                "-shared",
                "-fPIC",
                str(tree / "lib.cpp"),
                "-o",
                str(tree / "lib.so"),
            ]
        )


@dataclass
class Report:
    family: str
    cells: int = 0
    #: Cells the compiler contradicts the Lean model on.
    refuted: dict[str, str] = field(default_factory=dict)
    #: Cells whose report is right about the change and more severe than the least
    #: that a client meets.
    stricter: int = 0
    problems: dict[str, str] = field(default_factory=dict)
    #: Findings above COMPATIBLE about anything but a cell: the pair changed
    #: nothing else.
    strays: list[str] = field(default_factory=list)
    #: The :data:`_ADVISORIES` among them, by kind.
    advisories: dict[str, int] = field(default_factory=dict)


def shards(families: Iterable[str]) -> list[tuple[str, int]]:
    """``(family, part)`` for every library pair the *families* need."""
    return [
        (name, part)
        for name in families
        for part in range(math.ceil(len(list(cells((name,)))) / _shard_size(name)))
    ]


def _shard_size(family: str) -> int:
    standard = any(not name.startswith("sycl/") for name in INCLUDES.get(family, ()))
    return _SHARD_WITH_STANDARD_HEADERS if standard else _SHARD


def shard_cells(shard: tuple[str, int]) -> list[Cell]:
    family, part = shard
    size = _shard_size(family)
    return list(cells((family,)))[part * size : (part + 1) * size]


def judge_shard(
    shard: tuple[str, int], out: Path, compiler: str = "g++", backend: str = "castxml"
) -> Report:
    from abiforge.checkers.abicheck import CHECKER, snapshot

    family, part = shard
    chosen = shard_cells(shard)
    directory = out / f"{family}.{part}"
    command = [compiler, "-w", _STANDARD, "-I", str(DECLARATIONS)]
    build(chosen, directory, command)
    facts = observe(chosen, directory, command)
    sides = []
    for side in ("old", "new"):
        library = directory / side / "lib.so"
        _run(["strip", str(library)])
        sides.append(
            snapshot(
                library,
                [directory / side / "api.h"],
                version=side,
                is_cxx=True,
                backend=backend,
                gcc_options=_STANDARD,
                include_roots=[DECLARATIONS],
            )
        )
    judged = CHECKER.judge(sides[0], sides[1])
    report = Report(family, len(chosen))
    found: dict[str, list[Finding]] = {}
    for finding in judged.findings:
        names = set(_CELL.findall(f"{finding.symbol} {finding.qualified_name or ''}"))
        for name in names:
            found.setdefault(name, []).append(finding)
        if names or finding.impact == "COMPATIBLE":
            continue
        if finding.kind in _ADVISORIES and finding.impact == "COMPATIBLE_WITH_RISK":
            seen = report.advisories.get(finding.kind, 0)
            report.advisories[finding.kind] = seen + 1
        else:
            report.strays.append(finding.describe())
    for cell in chosen:
        if refuted := model_problem(cell, facts[cell.name]):
            report.refuted[cell.name] = refuted
        problem = expected(cell).problem(found.get(cell.name, []))
        if problem:
            report.problems[cell.name] = f"{cell.slot(0)} -> {cell.slot(1)}: {problem}"
        elif _worst(found.get(cell.name, [])) != expected(cell).minimum:
            report.stricter += 1
    return report


def compare_declarations(shard: tuple[str, int], out: Path, sdk: str) -> Report:
    """Where *sdk* gives a cell another symbol or type fact than the declarations
    or than the Lean model."""
    family, part = shard
    chosen = shard_cells(shard)
    answers = []
    for lane, compiler in (
        ("declarations", ["g++", "-w", _STANDARD, "-I", str(DECLARATIONS)]),
        ("sdk", [sdk, "-fsycl", "-fsycl-host-only", "-w", _STANDARD]),
    ):
        directory = out / lane / f"{family}.{part}"
        build(chosen, directory, compiler)
        sides = [exports(directory / side / "lib.so") for side in ("old", "new")]
        answers.append((observe(chosen, directory, compiler), sides))
    (host, host_symbols), (real, real_symbols) = answers
    report = Report(family, len(chosen))
    for cell in chosen:
        name = cell.name
        if refuted := model_problem(cell, real[name]):
            report.refuted[name] = refuted
        if host[name] != real[name] or any(
            a.get(name) != b.get(name)
            for a, b in zip(host_symbols, real_symbols, strict=True)
        ):
            report.problems[name] = "the declarations differ from the SDK"
    return report


def record(lane: str, reports: Iterable[Report]) -> None:
    """Replace *lane*'s rows of the receipt."""
    receipt = json.loads(RECEIPT.read_text()) if RECEIPT.exists() else {}
    for report in reports:
        receipt.setdefault(report.family, {})[lane] = {
            "cells": report.cells,
            "agree": report.cells - len({*report.refuted, *report.problems}),
            "known": [],
            **(
                {}
                if lane == "sdk"
                else {"stricter": report.stricter, "advisories": report.advisories}
            ),
        }
    ordered = {name: receipt[name] for name in FAMILIES if name in receipt}
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(ordered, indent=1) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--family", default=",".join(FAMILIES))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--compiler", default="g++")
    parser.add_argument("--backend", default="castxml")
    parser.add_argument("--sdk", help="compare the declarations with this compiler")
    parser.add_argument("--write", action="store_true", help=f"update {RECEIPT.name}")
    args = parser.parse_args(argv)
    names = list(dict.fromkeys(args.family.split(",")))
    if unknown := sorted(set(names) - set(FAMILIES)):
        parser.error(f"unknown families {unknown}; known: {sorted(FAMILIES)}")
    for compiler in filter(None, (args.compiler, args.sdk)):
        if shutil.which(compiler) is None:
            parser.error(f"{compiler} is not on PATH")
    merged = {name: Report(name) for name in names}
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [
            pool.submit(compare_declarations, shard, args.out, args.sdk)
            if args.sdk
            else pool.submit(judge_shard, shard, args.out, args.compiler, args.backend)
            for shard in shards(names)
        ]
        for job in jobs:
            part = job.result()
            report = merged[part.family]
            report.cells += part.cells
            report.refuted |= part.refuted
            report.problems |= part.problems
            report.stricter += part.stricter
            report.strays += part.strays
            for kind, number in part.advisories.items():
                report.advisories[kind] = report.advisories.get(kind, 0) + number
    failed = 0
    for report in merged.values():
        (args.out / f"{report.family}.report.json").write_text(
            json.dumps(asdict(report), indent=1)
        )
        failed += len(report.refuted) + len(report.problems) + len(report.strays)
        print(
            f"{report.family}: {report.cells} cells, "
            f"{len(report.refuted)} refuted, {len(report.problems)} problems, "
            f"{len(report.strays)} strays"
        )
    if args.write and not failed:
        record("sdk" if args.sdk else args.backend, merged.values())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
