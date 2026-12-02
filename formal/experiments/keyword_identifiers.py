"""Check keyword reservation and exact return edits on contextual API names."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abicheck.workflows.compare.execute import run_compare_request
from abicheck.workflows.dump.request import run_dump_request
from abicheck.workflows.request_inputs import InputSpec
from abicheck.workflows.service_requests import CompareRequest, DumpRequest
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.keyword_identifiers import (
    CLIENT,
    CONTEXTUAL_NAMES,
    KEYWORDS,
    OPERATOR_WORDS,
    STATES,
    SYMBOLS,
    TYPES,
    State,
    header,
    provider,
)
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver

from .module_exports import EDITIONS

TABLE = Path(__file__).resolve().parents[1] / "fixtures/module_exports.csv"
Observation = tuple[bool, bool]


def keyword_observations(
    root: Path, compiler: str, standard: str, edition: str
) -> dict:
    syntax = [
        compiler,
        f"-std={standard}",
        "-pedantic-errors",
        "-fsyntax-only",
        "-x",
        "c++",
        "-",
    ]

    def accepts_identifier(word: str) -> bool:
        result = run(syntax, root, f"int {word}(int);\n", check=False)
        if result.returncode not in (0, 1) or (result.returncode and not result.stderr):
            raise ValueError((compiler, word, result.stderr))
        return result.returncode == 0

    reserved = [
        word for word in (*KEYWORDS, *OPERATOR_WORDS) if not accepts_identifier(word)
    ]
    identifiers = [word for word in CONTEXTUAL_NAMES if accepts_identifier(word)]
    if (
        len(reserved) != len(KEYWORDS) + len(OPERATOR_WORDS)
        or tuple(identifiers) != CONTEXTUAL_NAMES
    ):
        raise ValueError((compiler, standard, reserved, identifiers))
    unimplemented = []
    if edition == "c++26":
        if accepts_identifier("contract_assert"):
            unimplemented.append("contract_assert")
        else:
            reserved.append("contract_assert")
    return dict(
        reserved=reserved,
        accepted_identifiers=identifiers,
        unimplemented_keywords=unimplemented,
    )


def build(
    root: Path, state: State, standard: str, compiler: str, backend: str
) -> tuple[Path, Observation]:
    root.mkdir()
    api, source, library = (
        root / name for name in ("api.h", "provider.cpp", "libprobe.so")
    )
    api.write_text(header(state), encoding="utf-8")
    source.write_text(provider(state), encoding="utf-8")
    flags = [compiler, f"-std={standard}", "-pedantic-errors"]
    run([*flags, "-shared", "-fPIC", "-s", source, "-o", library], root)
    exports = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in exports.splitlines()} != set(SYMBOLS):
        raise ValueError((root, "unexpected ELF exports", exports))

    client = root / "client.cpp"
    client.write_text(CLIENT, encoding="utf-8")
    run([*flags, client, library, "-o", "client"], root)
    code = run([root / "client"], root, check=False).returncode
    if code != int(state[0]) * 2 + int(state[1]):
        raise ValueError((root, "client return types or calls differ", code, state))

    # The provider uses an explicit edition. The checker must infer its
    # language independently from this .h and the dynamic symbol table.
    snapshot = run_dump_request(
        DumpRequest(
            InputSpec(path=library, headers=(api,)),
            frontend=backend,
            depth="headers",
        )
    )
    path = root / "snapshot.json"
    save_snapshot(snapshot, path)
    return path, (bool(code & 2), bool(code & 1))


def check_pair(old: Path, new: Path, before: Observation, after: Observation) -> dict:
    diff = run_compare_request(
        CompareRequest(
            InputSpec(path=old), InputSpec(path=new), depth="headers", contract="all"
        )
    ).diff
    expected = sorted(
        ("func_return_changed", sym, TYPES[a], TYPES[b])
        for sym, a, b in zip(SYMBOLS, before, after, strict=True)
        if a != b
    )
    findings = sorted(
        (c.kind.value, c.symbol, c.old_value, c.new_value) for c in diff.changes
    )
    verdict = "BREAKING" if expected else "NO_CHANGE"
    if (diff.verdict.name, findings) != (verdict, expected):
        raise ValueError(
            (old.parent, new.parent, verdict, expected, diff.verdict, findings)
        )
    return dict(verdict=verdict, findings=findings)


def replay(
    root: Path, edition: str, compiler: str, backend: str, *, reduced: bool
) -> dict:
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME[edition])
    if standard is None:
        raise ValueError(f"{compiler} does not support {edition}")
    lexical = keyword_observations(root, compiler, standard, edition)
    snapshots, outcomes = {}, {}
    for state in STATES:
        path, observed = build(
            root / "-".join(str(int(x)) for x in state),
            state,
            standard,
            compiler,
            backend,
        )
        snapshots[state], outcomes[state] = path, observed
    canonical = {outcomes[state]: state for state in STATES if state[-1] == 0}
    with TABLE.open() as file:
        schedule = [
            ((bool(a), bool(b)), (bool(c), bool(d)))
            for a, b, c, d in (map(int, row) for row in csv.reader(file))
        ]
    reference = list(product(STATES, repeat=2))
    if set(schedule) != {(outcomes[a], outcomes[b]) for a, b in reference}:
        raise ValueError(
            "Lean schedule differs from the compiler-observed return types"
        )
    selected = (
        [(canonical[a], canonical[b]) for a, b in schedule] if reduced else reference
    )

    def compare(a: State, b: State) -> dict:
        return dict(
            old=a,
            new=b,
            **check_pair(snapshots[a], snapshots[b], outcomes[a], outcomes[b]),
        )

    return dict(
        edition=edition,
        compiler=compiler,
        backend=backend,
        lexical=lexical,
        outcomes=[(state, outcomes[state]) for state in STATES],
        reference_scenarios=len(reference),
        executed_scenarios=len(selected),
        rows=[compare(a, b) for a, b in selected],
        spelling_controls=[
            compare(canonical[outcomes[state]], state) for state in STATES if state[-1]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=EDITIONS, default="c++20")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-keywords-") as work:
        receipt = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
