"""Compare GCC's compile-time member pointer selections through DWARF."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest
from abiforge.checkers.abicheck import snapshot
from abiforge.model import expansion_statements
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.reflected_member_pointers import DWARF_TYPES, TYPES, header
from abiforge.model.simple_template_names import FACTORIES, STATES, SYMBOLS, State
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
Selection = tuple[int, int]


def build(
    root: Path,
    cc: str,
    flag: str,
    state: State,
    *,
    source: str | None = None,
    expansion: bool = False,
) -> tuple[Path, Selection]:
    root.mkdir()
    api = root / "api.hpp"
    library = root / "libmembers.so"
    make_header = expansion_statements.header if expansion else header
    types_by_function = expansion_statements.TYPES if expansion else TYPES
    dwarf_types = expansion_statements.DWARF_TYPES if expansion else DWARF_TYPES
    api.write_text(make_header(state) if source is None else source, encoding="utf-8")
    flags = [cc, flag, "-pedantic-errors", "-x", "c++"]
    if source is None and not expansion:
        flags.insert(2, "-freflection")
    run(
        [
            *flags,
            "-g",
            "-fno-eliminate-unused-debug-types",
            *(["-fvisibility-inlines-hidden"] if expansion else []),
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
    for fn, types, expected in zip(
        FACTORIES, types_by_function, state[:2], strict=True
    ):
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
        zip(SYMBOLS, (dwarf_types[0][first], dwarf_types[1][second]), strict=True)
    )
    if recorded != selected:
        raise ValueError((root, recorded, selected))
    stored = root / "snapshot.json"
    save_snapshot(evidence, stored)
    return stored, (first, second)


def expected_changes(
    old: Selection, new: Selection, *, expansion: bool = False
) -> list[tuple[str, str, str, str]]:
    dwarf_types = expansion_statements.DWARF_TYPES if expansion else DWARF_TYPES
    return sorted(
        ("func_return_changed", symbol, choices[before], choices[after])
        for symbol, choices, before, after in zip(
            SYMBOLS, dwarf_types, old, new, strict=True
        )
        if before != after
    )


def replay(
    root: Path, cc: str, *, reduced: bool, expansion: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME["c++26"])
    if standard is None:
        raise ValueError(f"{cc} cannot select C++26")
    flag = f"-std={standard}"
    invalid = run(
        [
            cc,
            flag,
            *([] if expansion else ["-freflection"]),
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        root,
        (
            "void invalid(){ template for (auto item : 42) { (void)item; } }\n"
            if expansion
            else "namespace scope {}\nusing Invalid = [:^^scope:];\n"
        ),
        check=False,
    )
    if (
        invalid.returncode != 1
        or ("decompose" if expansion else "type") not in invalid.stderr
        or "error:" not in invalid.stderr
    ):
        raise ValueError((cc, invalid.stderr))
    releases = {
        state: build(root / f"release-{i}", cc, flag, state, expansion=expansion)
        for i, state in enumerate(STATES)
    }
    canonical = {
        selected: state for state, (_, selected) in releases.items() if state[-1] == 0
    }
    with TABLE.open() as table:
        compact = [
            (canonical[a, b], canonical[c, d])
            for a, b, c, d in (map(int, row) for row in csv.reader(table))
        ]
    reference = list(product(STATES, repeat=2))

    def observe(pairs: list[tuple[State, State]]) -> set[tuple[Selection, Selection]]:
        return {(releases[old][1], releases[new][1]) for old, new in pairs}

    if observe(compact) != observe(reference) or len(compact) != len(
        observe(reference)
    ):
        raise ValueError(
            "Lean schedule differs from the compiler-observed pointer types"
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
        expected = expected_changes(before, after, expansion=expansion)
        verdict = "BREAKING" if expected else "NO_CHANGE"
        if (diff.verdict.name, findings) != (verdict, expected):
            raise ValueError((old, new, verdict, expected, diff.verdict.name, findings))
        return dict(old=old, new=new, verdict=verdict, findings=findings)

    selection = compact if reduced else reference
    return dict(
        edition="c++26",
        compiler=run([cc, "--version"], root).stdout.splitlines()[0],
        backend="dwarf",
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
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument(
        "--expansion",
        action="store_true",
        help="use template expansion to select member function pointers",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-reflected-member-") as work:
        receipt = replay(
            Path(work), args.cc, reduced=args.reduced, expansion=args.expansion
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
