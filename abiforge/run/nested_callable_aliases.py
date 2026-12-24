"""Replay outer and inner exception states for one nested callable pointer."""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_aliases import EDITIONS, _build
from abiforge.run.single_factors import run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

SCHEDULE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/nested_callable_aliases.csv"
)


class State(NamedTuple):
    outer: int
    inner: int
    named: int


@dataclass(frozen=True)
class Case:
    name: str
    returns_callback: bool
    member_callback: bool
    member_outer: bool
    old: State
    new: State

    def declarations(self, state: State) -> tuple[str, ...]:
        outer = f"Outer_{self.name}"
        inner = f"Inner_{self.name}"
        callback = f"Callback_{self.name}"
        pointer = (
            "int (Owner::*)(int) const &" if self.member_callback else "int (*)(int)"
        )
        inner_type = f"{pointer} noexcept({inner})"
        slot = callback if state.named else inner_type
        declarator, receiver = (
            ("(Owner::*)", " const &") if self.member_outer else ("(*)", "")
        )
        target = (
            f"auto {declarator}(short){receiver} noexcept({outer}) -> {slot}"
            if self.returns_callback
            else f"void {declarator}(short, {slot}, double){receiver} noexcept({outer})"
        )
        return (
            f"constexpr bool {outer} = {state.outer};",
            f"constexpr bool {inner} = {state.inner};",
            f"using {callback} = {inner_type};",
            f"using {self.name} = {target};",
        )

    @property
    def changed(self) -> bool:
        return self.old[:2] != self.new[:2]


def _pairs(reduced: bool) -> list[tuple[State, State]]:
    if reduced:
        with SCHEDULE.open(encoding="utf-8", newline="") as stream:
            return [
                (State(*row[:3]), State(*row[3:]))
                for row in (tuple(map(int, record)) for record in csv.reader(stream))
            ]
    states = [State(*bits) for bits in itertools.product((0, 1), repeat=3)]
    return list(itertools.product(states, repeat=2))


def check_alias_replay(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    before: list[str],
    after: list[str],
    expected: dict[str, bool],
    *,
    castxml_compiler: str | None = None,
) -> set[str]:
    """Compile both operands and check the expected type relation on the consumer."""
    old, new = _alias_replay_snapshots(
        root,
        cc,
        flag,
        backend,
        before,
        after,
        expected,
        castxml_compiler=castxml_compiler,
    )
    judgement = CHECKER.judge(old, new)
    if judgement.verdict == "REFUSED":
        raise ValueError("abicheck refused the comparison")
    return {
        change.symbol
        for change in judgement.findings
        if change.kind == "TYPEDEF_BASE_CHANGED"
    }


def _alias_replay_snapshots(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    before: list[str],
    after: list[str],
    expected: dict[str, bool],
    *,
    castxml_compiler: str | None,
    clang_compiler: str | None = None,
    public_headers: tuple[Path, ...] = (),
) -> list[AbiSnapshot]:
    old = _build(root / "old", cc, flag, before)
    new = _build(root / "new", cc, flag, after)
    client = [
        '#include "owners.hpp"',
        'namespace before {\n#include "old/api.hpp"\n}',
        'namespace after {\n#include "new/api.hpp"\n}',
    ]
    client.extend(
        f"static_assert(__is_same(before::{name}, after::{name}) == "
        f'{str(not changed).lower()}, "{name}");'
        for name, changed in expected.items()
    )
    run(
        [cc, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        "\n".join(client),
    )
    snapshots = [
        snapshot(
            library,
            (header, *public_headers),
            version="1",
            is_cxx=True,
            backend=backend,
            compiler=castxml_compiler if backend == "castxml" else clang_compiler,
            gcc_options=flag,
        )
        for library, header in (old, new)
    ]
    if any(not snap.from_headers or snap.ast_producer != backend for snap in snapshots):
        raise ValueError(f"{backend} header evidence unavailable")
    return snapshots


class MemberCallbackAlias(NamedTuple):
    name: str
    form: str
    qualified_pointer: bool
    old: State
    new: State

    def type_spelling(self, state: State, *, written: bool = False) -> str:
        record, nonthrowing, named = state
        space = "second" if record else "first"
        scope = f"Selected_{self.name}" if written and named else space
        owner = "Owner::*const" if self.qualified_pointer else "Owner::*"
        if written and self.form == "typedef":
            owner += f" {self.name}"
        exception = (
            f" noexcept({str(bool(nonthrowing)).lower()})"
            if written
            else (" noexcept" if nonthrowing else "")
        )
        return f"int (*{owner})({scope}::Item){exception}"

    def declarations(self, state: State) -> tuple[str, str]:
        space = "second" if state.outer else "first"
        pointer = self.type_spelling(state, written=True)
        declaration = (
            f"using {self.name} = {pointer};"
            if self.form == "using"
            else f"typedef {pointer};"
        )
        return f"namespace Selected_{self.name} = ::{space};", declaration


def replay_member_callback_aliases(
    root: Path, cc: str, edition: str, backend: str, *, reduced: bool
) -> dict:
    cc = resolve_driver(cc)
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if config.year < 2017 or standard is None:
        raise ValueError(
            f"callback field aliases require C++17 or newer, got {cc} {edition}"
        )
    flag = f"-std={standard}"
    pairs = _pairs(reduced)
    cases = [
        MemberCallbackAlias(
            f"Alias_{form}_{int(qualified)}_{index}", form, qualified, old, new
        )
        for form, qualified, (index, (old, new)) in itertools.product(
            ("using", "typedef"), (False, True), enumerate(pairs)
        )
    ]
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n"
        "namespace first { struct Item { int value; }; }\n"
        "namespace second { struct Item { int value; }; }\n",
        encoding="utf-8",
    )
    expected = {case.name: case.old[:2] != case.new[:2] for case in cases}
    snapshots = _alias_replay_snapshots(
        root,
        cc,
        flag,
        backend,
        [line for case in cases for line in case.declarations(case.old)],
        [line for case in cases for line in case.declarations(case.new)],
        expected,
        castxml_compiler=cc,
        clang_compiler=cc,
        public_headers=(root / "owners.hpp",),
    )
    old, new = snapshots
    observed_types = [
        {
            occurrence.entity_id.leaf_name: entity.nested_callable_alias_signature.value
            for occurrence, entity in snapshot.canonical_ir.occurrences.items()
            if occurrence.entity_id.leaf_name in expected
        }
        for snapshot in snapshots
        if snapshot.canonical_ir is not None
    ]
    if len(observed_types) != 2:
        raise ValueError(f"{backend}: no canonical alias evidence")
    judged = CHECKER.judge(old, new)
    findings = {
        finding.symbol: [finding.kind, finding.old_value, finding.new_value]
        for finding in judged.findings
    }
    changed = {name for name, differs in expected.items() if differs}
    # The namespace each case selects its class through is retargeted with it.
    retargeted = {
        f"Selected_{case.name}" for case in cases if case.old.outer != case.new.outer
    }
    reported = {
        name for name, row in findings.items() if row[0] == "NAMESPACE_ALIAS_CHANGED"
    }
    if (
        judged.verdict != "BREAKING"
        or len(findings) != len(judged.findings)
        or findings.keys() - reported != changed
        or reported != retargeted
    ):
        raise ValueError(
            f"{backend}: unexpected member callback alias verdict {judged.verdict} or findings {judged.kinds}. "
            f"Missing {sorted(changed - findings.keys())[:5]}, unexpected {sorted(findings.keys() - changed - retargeted)[:5]}"
        )
    rows = []
    for case in cases:
        old_type = observed_types[0].get(case.name)
        new_type = observed_types[1].get(case.name)
        finding = findings.get(case.name)
        if (old_type, new_type) != (
            case.type_spelling(case.old),
            case.type_spelling(case.new),
        ) or (
            finding is not None
            and finding != ["TYPEDEF_BASE_CHANGED", old_type, new_type]
        ):
            raise ValueError(
                f"{backend} {case}: unexpected alias types {old_type!r}, {new_type!r}, {finding}"
            )
        rows.append(
            dict(
                alias=case.name,
                form=case.form,
                qualified_pointer=case.qualified_pointer,
                old=case.old,
                new=case.new,
                old_type=old_type,
                new_type=new_type,
                finding=finding,
            )
        )
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        scheduled_pairs_per_profile=len(pairs),
        rows=rows,
    )


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    config = STANDARD_BY_NAME[edition]
    standard = std_flag_for_driver(cc, config)
    if config.year < 2017 or standard is None:
        raise ValueError(
            f"nested exception types require C++17 or newer, got {cc} {edition}"
        )
    flag = f"-std={standard}"
    pairs = _pairs(reduced)
    cases = [
        Case(
            f"Alias_{int(result)}_{int(inner)}_{int(outer)}_{index}",
            result,
            inner,
            outer,
            old,
            new,
        )
        for result, inner, outer, (index, (old, new)) in itertools.product(
            (False, True), (False, True), (False, True), enumerate(pairs)
        )
    ]
    (root / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    changed = check_alias_replay(
        root,
        cc,
        flag,
        backend,
        [line for case in cases for line in case.declarations(case.old)],
        [line for case in cases for line in case.declarations(case.new)],
        {case.name: case.changed for case in cases},
    )
    return dict(
        edition=edition,
        backend=backend,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        reference_pairs_per_profile=64,
        scheduled_pairs_per_profile=len(pairs),
        rows=[
            dict(
                alias=case.name,
                old=case.old,
                new=case.new,
                expected=case.changed,
                found=case.name in changed,
            )
            for case in cases
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=EDITIONS[2:], default="c++17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--member-callback-fields", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-nested-callables-") as work:
        run_replay = (
            replay_member_callback_aliases if args.member_callback_fields else replay
        )
        report = run_replay(
            Path(work), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not args.member_callback_fields and any(
        row["expected"] != row["found"] for row in report["rows"]
    ):
        raise SystemExit(
            "Nested callable aliases disagree with the compiler type oracle"
        )


if __name__ == "__main__":
    main()
