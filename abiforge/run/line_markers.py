"""Replay GNU line markers and equivalent standard line directives."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections import Counter
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.line_markers import FILES, GRAMMAR_HEAD, LINES, header
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/line_markers.csv"
EDITIONS = ("c++17", "c++20", "c++23", "c++26")
State = tuple[int, str, bool]
Location = tuple[int, str]

CLIENT = r"""#include "api.hpp"
extern "C" int printf(const char*, ...);
int main() {
    printf("%d\n%s\n%d\n%s\n%d\n", api::number, api::filename,
           control::number, control::filename, anchor());
}
"""


def build(
    root: Path, cc: str, iso_flag: str, backend: str, state: State
) -> tuple[AbiSnapshot, Location]:
    line, filename, standard = state
    gnu_flag = iso_flag.replace("c++", "gnu++")
    root.mkdir()
    source = root / "api.hpp"
    source.write_text(header(line, filename, standard_spelling=standard))
    library = root / "libprobe.so"
    run(
        [cc, gnu_flag, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", library],
        root,
        '#include "api.hpp"\nint anchor() { return 42; }\n',
    )
    exports = run(["nm", "-D", "--defined-only", library], root).stdout.splitlines()
    if {row.split()[-1] for row in exports} != {"anchor"}:
        raise ValueError(f"{state}: line directive changed ELF exports")
    run(
        [
            cc,
            gnu_flag,
            "-x",
            "c++",
            "-",
            "-o",
            "client",
            "-L.",
            "-lprobe",
            "-Wl,-rpath,$ORIGIN",
        ],
        root,
        CLIENT,
    )
    output = run([root / "client"], root).stdout.splitlines()
    if output != [str(line), filename, "17", "control.hpp", "42"]:
        raise ValueError(f"{state}: unexpected compiled client output {output}")

    # Strict-mode acceptance is outside the value projection. Verify it
    # even when the compact schedule uses only GNU spellings.
    strict = run(
        [cc, iso_flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        CLIENT,
        check=False,
    )
    if standard and strict.returncode:
        raise ValueError(f"{state}: strict compiler rejected #line: {strict.stderr}")
    if not standard and (
        strict.returncode != 1
        or "line directive" not in strict.stderr
        or "extension" not in strict.stderr
    ):
        raise ValueError(
            f"{state}: strict compiler did not reject the GNU marker: {strict.stderr}"
        )
    return inspect(library, source, backend, [gnu_flag]), (int(output[0]), output[1])


def _check(
    before: tuple[AbiSnapshot, Location], after: tuple[AbiSnapshot, Location]
) -> None:
    old, (old_line, old_file) = before
    new, (new_line, new_file) = after
    expected = Counter(
        ("CONSTANT_CHANGED", name, a, b)
        for name, a, b in (
            ("api::number", str(old_line), str(new_line)),
            ("api::filename", json.dumps(old_file), json.dumps(new_file)),
        )
        if a != b
    )
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    actual = Counter((f.kind, f.symbol, f.old_value, f.new_value) for f in findings)
    if actual != expected or verdict != ("API_BREAK" if expected else "NO_CHANGE"):
        raise ValueError(
            f"{before[1]} to {after[1]}: {verdict} {actual}, expected {expected}"
        )


def replay(
    root: Path, cc: str, backend: str, edition: str, *, reduced: bool = False
) -> dict[str, object]:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{cc} cannot select {edition}")
    iso_flag = f"-std={standard}"
    states = tuple(product(LINES, FILES, (False, True)))
    releases = {
        state: build(root / f"release-{index}", cc, iso_flag, backend, state)
        for index, state in enumerate(states)
    }
    with TABLE.open() as source:
        canonical = [
            ((LINES[a], FILES[b], False), (LINES[c], FILES[d], False))
            for a, b, c, d in (map(int, row) for row in csv.reader(source))
        ]
    reference = list(product(states, repeat=2))
    selected = canonical if reduced else reference

    def observe(rows: list[tuple[State, State]]) -> list[tuple[Location, Location]]:
        return [(releases[old][1], releases[new][1]) for old, new in rows]

    projection = set(observe(reference))
    compact = observe(canonical)
    if set(compact) != projection or len(compact) != len(projection):
        raise ValueError("the compiler observations disagree with the Lean projection")
    for old, new in selected:
        _check(releases[old], releases[new])
    for line, file in product(LINES, FILES):
        _check(releases[line, file, False], releases[line, file, True])
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": edition,
        "profile": "GNU line-marker extension",
        "grammar_head": GRAMMAR_HEAD,
        "reference_scenarios": len(reference),
        "executed_scenarios": len(selected),
        "spelling_controls": len(LINES) * len(FILES),
        "strict_rejections": len(LINES) * len(FILES),
        "compact_rows": compact,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    parser.add_argument("--std", choices=EDITIONS, default=EDITIONS[0])
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        receipt = replay(
            Path(work), args.cc, args.backend, args.std, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
