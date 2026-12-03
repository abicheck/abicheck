"""Compare GCC's compile-time member pointer selections through DWARF."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model import (
    annotation_blocks,
    expansion_statements,
    member_signature_indirections,
    member_signature_nested,
    member_signature_returns,
    reflected_member_pointers,
)
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.simple_template_names import FACTORIES, STATES, SYMBOLS, State
from abiforge.run.single_factors import run
from abiforge.run.toolchains import (
    compiler_crashed,
    compiler_diagnostics,
    resolve_driver,
    std_flag_for_driver,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ORDERED_TABLE = "module_exports.csv"
FINDINGS_TABLE = "member_pointer_findings.csv"
ISOLATED_TABLE = "member_pointer_isolated.csv"
Selection = tuple[int, int]
TypeChoices = tuple[tuple[str, ...], tuple[str, ...]]


@dataclass(frozen=True)
class Witness:
    header: Callable[[State], str]
    types: TypeChoices
    dwarf_types: TypeChoices
    invalid_source: str
    rejection: str
    compiler_flags: tuple[str, ...] = ()
    debug_flags: tuple[str, ...] = ("-fno-eliminate-unused-debug-types",)
    edition: str = "c++26"


REFLECTION = Witness(
    reflected_member_pointers.header,
    reflected_member_pointers.TYPES,
    reflected_member_pointers.DWARF_TYPES,
    "namespace scope {}\nusing Invalid = [:^^scope:];\n",
    "expected type-specifier before '[:' token",
    compiler_flags=("-freflection",),
)
EXPANSION = Witness(
    expansion_statements.header,
    expansion_statements.TYPES,
    expansion_statements.DWARF_TYPES,
    "void invalid(){ template for (auto item : 42) { (void)item; } }\n",
    "decompose",
    debug_flags=("-fno-eliminate-unused-debug-types", "-fvisibility-inlines-hidden"),
)
ANNOTATIONS = Witness(
    annotation_blocks.header,
    annotation_blocks.TYPES,
    annotation_blocks.DWARF_TYPES,
    annotation_blocks.header((0, 0, 0)).replace("^^decltype(&Owner::first_left)", "42"),
    "value cannot be extracted",
    compiler_flags=("-freflection",),
    debug_flags=("-fvisibility-inlines-hidden",),
)
INDIRECTIONS = Witness(
    member_signature_indirections.header,
    member_signature_indirections.TYPES,
    member_signature_indirections.TYPES,
    member_signature_indirections.header((0, 0, 0))
    + "static_assert(__is_same(decltype(second()), "
    + member_signature_indirections.TYPES[1][1]
    + "));\n",
    "static assertion failed",
    debug_flags=("-fvisibility-inlines-hidden",),
    edition="c++20",
)
COMPOSED_RETURNS = Witness(
    member_signature_returns.header,
    member_signature_returns.TYPES,
    member_signature_returns.TYPES,
    member_signature_returns.header((0, 0, 0))
    + "static_assert(__is_same(decltype(second()), "
    + member_signature_returns.TYPES[1][0].replace("[2][3]", "[3][2]")
    + "));\n",
    "static assertion failed",
    debug_flags=("-fvisibility-inlines-hidden",),
    edition="c++20",
)
NESTED_MEMBERS = Witness(
    member_signature_nested.header,
    member_signature_nested.TYPES,
    member_signature_nested.TYPES,
    member_signature_nested.header((0, 0, 0))
    + "static_assert(__is_same(decltype(second()), "
    + "int (boxes::left::Owner::* (boxes::Owner::*)(void) const &)(int) volatile &&));\n",
    "static assertion failed",
    debug_flags=("-fvisibility-inlines-hidden",),
    edition="c++20",
)


def build(
    root: Path,
    cc: str,
    flag: str,
    state: State,
    *,
    source: str | None = None,
    witness: Witness = REFLECTION,
) -> tuple[Path, Selection]:
    root.mkdir()
    api = root / "api.hpp"
    library = root / "libmembers.so"
    api.write_text(
        witness.header(state) if source is None else source, encoding="utf-8"
    )
    flags = [cc, flag, "-pedantic-errors", "-x", "c++"]
    if source is None:
        flags.extend(witness.compiler_flags)
    run(
        [
            *flags,
            "-g",
            *witness.debug_flags,
            "-shared",
            "-fPIC",
            "-",
            "-o",
            library,
        ],
        root,
        '#include "api.hpp"\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {line.split()[-1] for line in exports} != set(SYMBOLS):
        raise ValueError((root, exports))

    observed = []
    for fn, types, expected in zip(FACTORIES, witness.types, state[:2], strict=True):
        accepted = []
        for i, cpp_type in enumerate(types):
            check = run(
                [*flags, "-fsyntax-only", "-"],
                root,
                f'#include "api.hpp"\nstatic_assert(__is_same(decltype({fn}()), {cpp_type}));\n',
                check=False,
            )
            if check.returncode == 0:
                accepted.append(i)
            elif check.returncode != 1 or "static assertion failed" not in check.stderr:
                raise ValueError((root, fn, check.stderr))
        if accepted != [expected]:
            raise ValueError((root, fn, accepted))
        observed.append(accepted[0])
    first, second = observed
    evidence = snapshot(
        library, [], version=root.name, is_cxx=True, backend="clang", gcc_options=flag
    )
    if evidence.from_headers or evidence.declarations.debug_layout is None:
        raise ValueError(f"{root}: expected DWARF without headers")
    recorded = {
        fn.mangled: fn.return_type
        for fn in evidence.declarations.functions
        if fn.mangled in SYMBOLS
    }
    selected = dict(
        zip(
            SYMBOLS,
            (witness.dwarf_types[0][first], witness.dwarf_types[1][second]),
            strict=True,
        )
    )
    if recorded != selected:
        raise ValueError((root, recorded, selected))
    stored = root / "snapshot.json"
    save_snapshot(evidence, stored)
    return stored, (first, second)


def expected_changes(
    old: Selection, new: Selection, *, witness: Witness = REFLECTION
) -> list[tuple[str, str, str, str]]:
    return sorted(
        ("func_return_changed", symbol, choices[before], choices[after])
        for symbol, choices, before, after in zip(
            SYMBOLS, witness.dwarf_types, old, new, strict=True
        )
        if before != after
    )


def replay(
    root: Path, cc: str, *, table: str | None, witness: Witness = REFLECTION
) -> dict[str, object]:
    cc = resolve_driver(cc)
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[witness.edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {witness.edition}")
    flag = f"-std={standard}"
    invalid = run(
        [
            cc,
            flag,
            *witness.compiler_flags,
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        root,
        witness.invalid_source,
        check=False,
    )
    if (
        invalid.returncode != 1
        or compiler_crashed(invalid)
        or not any(
            witness.rejection in error for error in compiler_diagnostics(invalid.stderr)
        )
    ):
        raise ValueError((cc, invalid.stderr))
    releases = {
        state: build(root / f"release-{i}", cc, flag, state, witness=witness)
        for i, state in enumerate(STATES)
    }
    canonical = {
        selected: state for state, (_, selected) in releases.items() if state[-1] == 0
    }
    reference = list(product(STATES, repeat=2))
    selection = reference
    if table is not None:
        with (FIXTURES / table).open() as rows:
            selection = [
                (canonical[a, b], canonical[c, d])
                for a, b, c, d in (map(int, row) for row in csv.reader(rows))
            ]

        def observe(pairs: list[tuple[State, State]]) -> set[object]:
            types = [(releases[old][1], releases[new][1]) for old, new in pairs]
            if table == ORDERED_TABLE:
                return set(types)
            reports = (
                expected_changes(old, new, witness=witness) for old, new in types
            )
            return {
                tuple(report)
                for report in reports
                if table != ISOLATED_TABLE or len(report) <= 1
            }

        expected = observe(reference)
        if observe(selection) != expected or len(selection) != len(expected):
            raise ValueError(
                f"{table}: Lean schedule differs from the compiler projection"
            )

    def compare(old: State, new: State) -> dict[str, object]:
        older, before = releases[old]
        newer, after = releases[new]
        diff = run_compare_request(
            CompareRequest(InputSpec(path=older), InputSpec(path=newer), depth="binary")
        ).diff
        findings = sorted(
            (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
        )
        expected = expected_changes(before, after, witness=witness)
        verdict = "BREAKING" if expected else "NO_CHANGE"
        if (diff.verdict.name, findings) != (verdict, expected):
            raise ValueError((old, new, verdict, expected, diff.verdict.name, findings))
        return dict(old=old, new=new, verdict=verdict, findings=findings)

    return dict(
        edition=witness.edition,
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend="dwarf",
        schedule=table,
        reference_scenarios=len(reference),
        executed_scenarios=len(selection),
        outcomes=[(state, selected) for state, (_, selected) in releases.items()],
        rows=[compare(old, new) for old, new in selection],
        spelling_controls=[
            compare(canonical[selected], state)
            for state, (_, selected) in releases.items()
            if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++-16")
    schedule = parser.add_mutually_exclusive_group()
    schedule.add_argument(
        "--reduced",
        action="store_const",
        dest="table",
        const=ORDERED_TABLE,
        help="replay one pair per ordered type observation",
    )
    schedule.add_argument(
        "--findings-only",
        action="store_const",
        dest="table",
        const=FINDINGS_TABLE,
        help="replay one pair per exact set of findings",
    )
    schedule.add_argument(
        "--isolated-findings",
        action="store_const",
        dest="table",
        const=ISOLATED_TABLE,
        help="replay unchanged pairs and each direction with only one changed factory",
    )
    witness = parser.add_mutually_exclusive_group()
    witness.add_argument(
        "--expansion",
        action="store_const",
        dest="witness",
        const=EXPANSION,
        help="use template expansion to select member function pointers",
    )
    witness.add_argument(
        "--annotations",
        action="store_const",
        dest="witness",
        const=ANNOTATIONS,
        help="use annotations and an immediate block to select member function pointers",
    )
    witness.add_argument(
        "--indirections",
        action="store_const",
        dest="witness",
        const=INDIRECTIONS,
        help="select types reached through a pointer or a callback parameter",
    )
    witness.add_argument(
        "--composed-returns",
        action="store_const",
        dest="witness",
        const=COMPOSED_RETURNS,
        help="return callbacks and references to multidimensional arrays",
    )
    witness.add_argument(
        "--nested-members",
        action="store_const",
        dest="witness",
        const=NESTED_MEMBERS,
        help="return pointers to data members and member functions",
    )
    parser.set_defaults(witness=REFLECTION)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-reflected-member-") as work:
        receipt = replay(Path(work), args.cc, table=args.table, witness=args.witness)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
