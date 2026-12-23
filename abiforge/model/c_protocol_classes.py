# SPDX-License-Identifier: Apache-2.0
"""Derive selector classes and minimum schedules from documented contracts.

A change is a set of atoms. An old call with selector ``s`` breaks under a
change exactly when the change meets the dependencies of ``s``. Two selectors
therefore agree on every change exactly when their dependencies are equal,
which is the relation used for classes. No compiler, checker, argument size
or test outcome is consulted. The result covers this finite model only.
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Iterator
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from abiforge.model.c_protocols import (
    PROTOCOLS,
    Protocol,
    Record,
    Selector,
    Site,
    Unknown,
)

CHANGE_MODELS = ("shared", "per_selector")
OBJECTIVES = ("observations", "detection", "builds")
FORMAL = Path(__file__).resolve().parents[2] / "formal"
CLASSES_CSV = FORMAL / "fixtures/protocol_classes.csv"
MINIMA_CSV = FORMAL / "fixtures/protocol_minima.csv"
TABLES_LEAN = FORMAL / "lean/AbiLean/ProtocolTables.lean"
CLASSES_HEADER = (
    "protocol",
    "change_model",
    "selector",
    "class",
    "representative",
    "irreducible",
)
MINIMA_HEADER = (
    "protocol",
    "change_model",
    "objective",
    "candidates",
    "minimum",
    "schedule",
)


@dataclass(frozen=True)
class Class:
    id: int
    members: tuple[str, ...]
    atoms: frozenset[str]
    representative: str


@dataclass(frozen=True)
class Partition:
    classes: tuple[Class, ...]


@dataclass(frozen=True)
class Schedule:
    """``certificate`` is the lower bound.

    observations: representatives of irreducible classes, none replaceable;
    detection: atoms no two of which share a selector; builds: the atoms,
    each of which only its own singleton change can settle when all others
    are known to be dependencies.
    """

    selectors: tuple[str, ...]
    minimum: int
    certified: bool
    certificate: tuple[str, ...]


def _unique(what: str, values: Iterable[object]) -> None:
    repeated = [value for value, count in Counter(values).items() if count > 1]
    if repeated:
        raise ValueError(f"duplicate {what}: {repeated}")


def _contract_atoms(protocol: Protocol, selector: Selector) -> frozenset[str]:
    """The only place where a documented contract becomes dependencies."""
    where = f"{protocol.name}/{selector.name}"
    argument = selector.argument
    accessed = (*selector.reads, *selector.writes)
    sites = {site.name for site in protocol.sites}
    if not selector.source:
        raise ValueError(f"no source: {where}")
    if selector.site and (argument.kind != "pointee" or selector.site not in sites):
        raise ValueError(f"undocumented shared site {selector.site!r}: {where}")
    if argument.kind in ("none", "scalar"):
        if accessed or argument.record:
            raise ValueError(f"payload access without a pointer: {where}")
        payload: set[str] = set()
    elif argument.kind in ("record", "pointee"):
        if not accessed:
            raise ValueError(f"pointer with no documented reads or writes: {where}")
        if argument.kind == "record":
            fields = {r.name: r.fields for r in protocol.records}.get(argument.record)
            if fields is None:
                raise ValueError(f"unknown record {argument.record!r}: {where}")
            owner = argument.record
        else:
            fields = ("value",)
        unknown = set(accessed) - set(fields)
        if unknown:
            raise ValueError(f"unknown field {sorted(unknown)}: {where}")
        if argument.kind == "record":
            payload = {f"{owner}.{field}" for field in accessed}
        else:
            payload = {f"pointee@{selector.site or selector.name}"}
    else:
        raise ValueError(f"unknown argument kind {argument.kind!r}: {where}")
    if protocol.variadic and argument.kind != "none":
        # Without a documented common fetch each selector fetches for itself.
        payload.add("fetch" if "fetch" in sites else f"fetch@{selector.name}")
    return frozenset(payload)


def _validated(protocol: Protocol) -> dict[str, frozenset[str]]:
    if not protocol.selectors:
        raise ValueError(f"no selectors: {protocol.name}")
    for text in ("passing", "admissible", "observable"):
        if not getattr(protocol, text).strip():
            raise ValueError(f"no {text} statement: {protocol.name}")
    _unique(
        "selector",
        [s.name for s in protocol.selectors] + [u.name for u in protocol.unknown],
    )
    _unique("key", (s.key for s in protocol.selectors))
    _unique("atom", protocol.atoms)
    _unique("record", (r.name for r in protocol.records))
    _unique("site", (s.name for s in protocol.sites))
    facts: list[Record | Site | Unknown] = [
        *protocol.records,
        *protocol.sites,
        *protocol.unknown,
    ]
    for fact in facts:
        if not fact.source:
            raise ValueError(f"no source: {protocol.name}/{fact.name}")
    result = {s.name: _contract_atoms(protocol, s) for s in protocol.selectors}
    used = frozenset().union(*result.values())
    if used != set(protocol.atoms):
        raise ValueError(
            f"atoms of {protocol.name} disagree with its contracts: "
            f"{sorted(used ^ set(protocol.atoms))}"
        )
    return result


def dependencies(
    protocol: Protocol, change_model: str = "shared"
) -> dict[str, frozenset[str]]:
    """Dependencies of every selector with a known contract, in table order."""
    result = _validated(protocol)
    if change_model == "shared":
        return result
    if change_model == "per_selector":
        return {name: frozenset({name}) for name in result}
    raise ValueError(f"unknown change model: {change_model!r}")


def atoms(protocol: Protocol, change_model: str = "shared") -> tuple[str, ...]:
    """All atoms of a change model, in table order."""
    names = dependencies(protocol, change_model)
    return protocol.atoms if change_model == "shared" else tuple(names)


def partition(protocol: Protocol, change_model: str = "shared") -> Partition:
    """Group equal dependencies. Selectors of unknown contract are left out."""
    groups: dict[frozenset[str], list[str]] = {}
    for name, needed in dependencies(protocol, change_model).items():
        groups.setdefault(needed, []).append(name)
    return Partition(
        tuple(
            Class(index, tuple(members), needed, members[0])
            for index, (needed, members) in enumerate(groups.items())
        )
    )


def irreducible(classes: Partition) -> tuple[Class, ...]:
    """Classes that are not the union of strictly smaller classes.

    An empty dependency set is the empty union, so it is reducible: the
    outcome of a call that depends on nothing is known without a run.
    """
    return tuple(
        c
        for c in classes.classes
        if c.atoms
        != frozenset().union(*(d.atoms for d in classes.classes if d.atoms < c.atoms))
    )


def _packing(names: tuple[str, ...], classes: Partition) -> tuple[str, ...]:
    """The first largest set of atoms no two of which share a selector."""
    conflicts = {
        name: frozenset().union(*(c.atoms for c in classes.classes if name in c.atoms))
        for name in names
    }
    best: tuple[str, ...] = ()

    def search(chosen: tuple[str, ...], rest: tuple[str, ...]) -> None:
        nonlocal best
        if len(chosen) > len(best):
            best = chosen
        if len(chosen) + len(rest) <= len(best):
            return
        head, tail = rest[0], rest[1:]
        search((*chosen, head), tuple(n for n in tail if n not in conflicts[head]))
        search(chosen, tail)

    search((), names)
    return best


def _cover(classes: Partition, bound: int) -> tuple[str, ...]:
    """The first minimum cover in table order.

    Replacing a selector by the first member of its class keeps the union and
    never makes the list later, so first members are enough. Sizes below
    ``bound`` were excluded by the packing.
    """
    needed = frozenset().union(*(c.atoms for c in classes.classes))
    for size in range(bound, len(classes.classes) + 1):
        for chosen in combinations(classes.classes, size):
            if frozenset().union(*(c.atoms for c in chosen)) == needed:
                return tuple(c.representative for c in chosen)
    raise AssertionError("all classes together cover every atom")


def schedule(
    protocol: Protocol, objective: str, change_model: str = "shared"
) -> Schedule:
    """An exact minimum schedule. For ``builds`` the entries are atoms."""
    classes = partition(protocol, change_model)
    names = atoms(protocol, change_model)
    if objective == "observations":
        chosen = tuple(c.representative for c in irreducible(classes))
        return Schedule(chosen, len(chosen), True, chosen)
    if objective == "detection":
        packing = _packing(names, classes)
        chosen = _cover(classes, len(packing))
        return Schedule(chosen, len(chosen), len(packing) == len(chosen), packing)
    if objective == "builds":
        return Schedule(names, len(names), True, names)
    raise ValueError(f"unknown objective: {objective!r}")


def predicted(
    protocol: Protocol, change: frozenset[str], change_model: str = "shared"
) -> dict[str, bool]:
    """Whether each known old call breaks. Unknown selectors are absent."""
    foreign = set(change) - set(atoms(protocol, change_model))
    if foreign:
        raise ValueError(f"unknown atoms: {sorted(foreign)}")
    needed = dependencies(protocol, change_model)
    return {name: bool(needed[name] & change) for name in needed}


def builds(
    protocol: Protocol, change_model: str = "shared"
) -> tuple[frozenset[str], ...]:
    """The single-atom changes, which identify every dependency set."""
    return tuple(frozenset({name}) for name in atoms(protocol, change_model))


# Plausible groupings by descriptive facts. Each is wrong for some protocol.
WRONG_KEYS: dict[str, Callable[[Selector], Hashable]] = {
    "register_and_size": lambda s: (s.argument.register, s.argument.size),
    "last_key_number": lambda s: s.number,
    "c_type": lambda s: s.argument.ctype,
}


def refutations(
    protocol: Protocol, key: str | Callable[[Selector], Hashable]
) -> Iterator[tuple[str, str, frozenset[str]]]:
    """Every pair merged by ``key``, with a change that separates the pair."""
    group = WRONG_KEYS[key] if isinstance(key, str) else key
    needed = dependencies(protocol)
    for left, right in combinations(protocol.selectors, 2):
        apart = needed[left.name] ^ needed[right.name]
        if apart and group(left) == group(right):
            first = next(name for name in protocol.atoms if name in apart)
            yield left.name, right.name, frozenset({first})


def refute_merge(
    protocol: Protocol, key: str | Callable[[Selector], Hashable]
) -> tuple[str, str, frozenset[str]] | None:
    """The first refutation, or ``None`` when no merged pair differs."""
    return next(refutations(protocol, key), None)


# --- Lean ------------------------------------------------------------------


def _quoted(name: str) -> str:
    return f'"{name}"'


def _lean_list(items: Iterable[str]) -> str:
    return "[\n" + ",\n".join(f"    {item}" for item in items) + "]"


def lean_tables() -> str:
    """The generated ``AbiLean/ProtocolTables.lean``."""
    parts = [
        """/- Generated by `python -m abiforge.model.c_protocol_classes --lean`.
   Do not edit. Dependencies are derived from the documented contracts in
   abiforge/model/c_protocols.py. `deps` has one ascending list of atom
   indices for each selector. -/
namespace AbiLean.ProtocolTables

structure Table where
  name : String
  atoms : List String
  selectors : List String
  deps : List (List Nat)
"""
    ]
    for name, protocol in PROTOCOLS.items():
        needed = dependencies(protocol)
        rows = (
            str([i for i, atom in enumerate(protocol.atoms) if atom in needed[s]])
            for s in needed
        )
        parts.append(
            f"def {name} : Table where\n"
            f'  name := "{name}"\n'
            f"  atoms := {_lean_list(map(_quoted, protocol.atoms))}\n"
            f"  selectors := {_lean_list(map(_quoted, needed))}\n"
            f"  deps := {_lean_list(rows)}\n"
        )
    parts.append(
        f"def all : List Table := [{', '.join(PROTOCOLS)}]\n\n"
        "end AbiLean.ProtocolTables\n"
    )
    return "\n".join(parts)


def class_rows() -> list[tuple[str, ...]]:
    """Expected rows of the Lean class export, in export order."""
    rows: list[tuple[str, ...]] = []
    for name, protocol in PROTOCOLS.items():
        for model in CHANGE_MODELS:
            classes = partition(protocol, model)
            minimal = irreducible(classes)
            of = {member: c for c in classes.classes for member in c.members}
            rows += [
                (
                    name,
                    model,
                    selector,
                    str(c.id),
                    c.representative,
                    str(c in minimal).lower(),
                )
                for selector in dependencies(protocol, model)
                for c in (of[selector],)
            ]
    return rows


def minima_rows() -> list[tuple[str, ...]]:
    """Expected rows of the Lean minima export, in export order.

    Candidates are the selectors, or all nonempty changes for ``builds``.
    """
    rows: list[tuple[str, ...]] = []
    for name, protocol in PROTOCOLS.items():
        for model in CHANGE_MODELS:
            for objective in OBJECTIVES:
                plan = schedule(protocol, objective, model)
                candidates = (
                    2 ** len(atoms(protocol, model)) - 1
                    if objective == "builds"
                    else len(protocol.selectors)
                )
                rows.append(
                    (
                        name,
                        model,
                        objective,
                        str(candidates),
                        str(plan.minimum),
                        " ".join(plan.selectors),
                    )
                )
    return rows


def _compare(
    path: Path, header: tuple[str, ...], keys: int, expected: list[tuple[str, ...]]
) -> None:
    with path.open(newline="", encoding="utf-8") as stream:
        records = [tuple(row) for row in csv.reader(stream)]
    if not records or records[0] != header:
        raise ValueError(f"{path.name}: unexpected header")
    wanted = {row[:keys]: row for row in expected}
    seen = set()
    for row in records[1:]:
        key = row[:keys]
        if key in seen:
            raise ValueError(f"{path.name}: duplicate row {key}")
        seen.add(key)
        if key not in wanted:
            raise ValueError(f"{path.name}: unexpected row {key}")
        if row != wanted[key]:
            raise ValueError(f"{path.name}: Lean {row} is not Python {wanted[key]}")
    if len(seen) != len(wanted):
        raise ValueError(f"{path.name}: missing rows {sorted(wanted.keys() - seen)}")
    if records[1:] != expected:
        raise ValueError(f"{path.name}: rows are out of order")


def verify_lean(classes_csv: Path = CLASSES_CSV, minima_csv: Path = MINIMA_CSV) -> None:
    """Require the Lean exports to equal the independent Python results."""
    _compare(Path(classes_csv), CLASSES_HEADER, 3, class_rows())
    _compare(Path(minima_csv), MINIMA_HEADER, 3, minima_rows())


def main(arguments: list[str]) -> int:
    if arguments == ["--lean"]:
        sys.stdout.write(lean_tables())
    elif arguments == ["--verify"]:
        verify_lean()
    elif arguments:
        print("usage: c_protocol_classes [--lean | --verify]", file=sys.stderr)
        return 2
    else:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(MINIMA_HEADER)
        writer.writerows(minima_rows())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
