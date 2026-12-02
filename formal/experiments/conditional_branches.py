"""Replay ordered preprocessor arms with independent compiler and graph observations."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from dataclasses import replace
from pathlib import Path

from abicheck.buildsource.macro_graph import (
    EDGE_MACRO_CONTROLS_DECL,
    augment_graph_with_macro_dependencies,
    parse_clang_ast_decl_ranges,
)
from abicheck.buildsource.source_graph import SourceGraphSummary
from abicheck.diff_build_config import diff_matrix
from abicheck.model.graph_facts import CONF_HIGH, GraphNode
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abiforge.model.conditional_branches import ALTERNATE, CLIENT, FIRST, header
from abiforge.run.single_factors import run

TABLE = Path(__file__).resolve().parents[1] / "fixtures/conditional_branches.csv"
COMPILERS = (("gcc", "g++"), ("clang", "clang++"))


def check_arm(root, standard, a, b, arm):
    macros = {name: "1" for name, active in ((FIRST, a), (ALTERNATE, b)) if active}
    flags = [
        f"-std={standard}",
        "-pedantic-errors",
        *(f"-D{name}=1" for name in macros),
    ]
    for _, compiler in COMPILERS:
        run(
            [compiler, *flags, "-fsyntax-only", "-x", "c++", "-"],
            root,
            f'#include "api.hpp"\nstatic_assert(arm == {arm}, "selected arm");\n',
        )

    api = root / "api.hpp"
    ast = json.loads(
        run(
            [
                "clang++",
                *flags,
                "-fsyntax-only",
                "-x",
                "c++",
                "-Xclang",
                "-ast-dump=json",
                api,
            ],
            root,
        ).stdout
    )
    graph = SourceGraphSummary()
    # The graph enriches observed nodes. Supply both selector nodes so this
    # check isolates the polarity of the edges, including absent selectors.
    graph.add_node(
        GraphNode(
            id="decl://branch_api",
            kind="source_decl",
            label="branch_api",
            provenance="source_abi",
            confidence=CONF_HIGH,
        )
    )
    for name in (FIRST, ALTERNATE):
        graph.add_node(
            GraphNode(
                id=f"macro://{name}",
                kind="macro",
                label=name,
                provenance="source_abi",
                confidence=CONF_HIGH,
            )
        )
    augment_graph_with_macro_dependencies(
        graph,
        parse_clang_ast_decl_ranges(ast),
        source_lookup={str(api): api.read_text()},
    )
    found = sorted(
        [edge.src.removeprefix("macro://"), edge.attrs["negated"]]
        for edge in graph.edges
        if edge.kind == EDGE_MACRO_CONTROLS_DECL and edge.dst == "decl://branch_api"
    )
    expected = [[FIRST, not a]]
    if not a:
        expected.append([ALTERNATE, not b])
    if found != sorted(expected):
        raise ValueError((standard, a, b, arm, found, expected))
    return found, macros


def build(root, standard, side, contexts):
    root.mkdir()
    (root / "api.hpp").write_text(header(standard, inverted=bool(side)))
    conditions = {}
    configurations = []
    for (a, b), arm in sorted(contexts.items()):
        conditions[a, b], defines = check_arm(root, standard, a, b, arm)
        configurations.extend(
            {
                "id": f"{name}-a{a}b{b}",
                "compiler": compiler,
                "defines": defines,
                "flags": [f"-std={standard}", "-pedantic-errors"],
                "include_dirs": [str(root)],
            }
            for name, compiler in COMPILERS
        )
    manifest = parse_probe_spec(
        {
            "name": "ordered-conditional",
            "release_root": str(root),
            "configurations": configurations,
            "probes": [{"name": "arm", "headers": ["api.hpp"], "body": CLIENT}],
        }
    )
    matrix = run_probe_matrix(
        manifest,
        library_name="libprobe",
        version=str(side),
        work_dir=root / "probes",
        snapshot=False,
    )
    return matrix, conditions


def replay(root: Path, standard: str, *, reduced: bool):
    with TABLE.open() as file:
        cases = [
            tuple(map(int, row[:-1]))
            for row in csv.reader(file)
            if not reduced or row[-1] == "1"
        ]
    contexts: tuple[dict[tuple[int, int], int], ...] = ({}, {})
    for old, new, a, b, before, after in cases:
        contexts[old][a, b] = before
        contexts[new][a, b] = after
    releases = [
        build(root / str(side), standard, side, data)
        for side, data in enumerate(contexts)
    ]
    for old, new, a, b, before, after in cases:
        snapshots = []
        ids = {f"{name}-a{a}b{b}" for name, _ in COMPILERS}
        for side, arm in ((old, before), (new, after)):
            matrix = releases[side][0]
            results = [row for row in matrix.results if row.configuration_id in ids]
            if {row.configuration_id for row in results} != ids:
                raise ValueError((side, a, b, "missing compilers"))
            for row in results:
                if arm == 2:
                    valid = row.error and "public branch contract" in row.error
                else:
                    valid = bool(row.object_path) and row.error is None
                if not valid:
                    raise ValueError((side, a, b, arm, row.error))
            snapshots.append(replace(matrix, results=results))
        findings = sorted(
            change.symbol
            for change in diff_matrix(*snapshots)
            if change.kind.value == "consumer_probe_rejected"
        )
        expected = (
            sorted(f"{name}/arm" for name in ids) if before != 2 and after == 2 else []
        )
        if findings != expected:
            raise ValueError((standard, old, new, a, b, findings, expected))
        yield dict(
            old=old,
            new=new,
            first=a,
            alternate=b,
            old_arm=before,
            new_arm=after,
            old_guards=releases[old][1][a, b],
            new_guards=releases[new][1][a, b],
            attributed=findings,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--std", choices=("c++20", "c++23", "c++26"), required=True)
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        rows = list(replay(Path(work), args.std, reduced=args.reduced))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
